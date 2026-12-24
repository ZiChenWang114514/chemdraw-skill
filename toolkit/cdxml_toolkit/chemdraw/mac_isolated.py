"""Target a fresh ChemDraw process by PID for application-level reaction commands."""
from __future__ import annotations

from pathlib import Path
import plistlib
import subprocess

from . import mac_automation as mac
from ..runtime_support import native_io
from ..runtime_support.resource_lock import native_resource_lock


# Foundation sends to a kernel process descriptor. Unlike application-by-bundle
# lookup, this cannot route a command to an already-open ChemDraw instance.
# Event, property and command identifiers come from the installed ChemDraw.sdef.
_PID_SCRIPT = r"""
ObjC.import("AppKit");
const Descriptor = $.NSAppleEventDescriptor;
function code(fourChars) {
    return Array.from(fourChars).reduce((value, ch) => value * 256 + ch.charCodeAt(0), 0);
}
function type(value) { return Descriptor.descriptorWithTypeCode(code(value)); }
function object(className, form, key, container = Descriptor.nullDescriptor) {
    const ref = Descriptor.recordDescriptor;
    ref.setDescriptorForKeyword(type(className), code("want"));
    ref.setDescriptorForKeyword(Descriptor.descriptorWithEnumCode(code(form)), code("form"));
    ref.setDescriptorForKeyword(key, code("seld"));
    ref.setDescriptorForKeyword(container, code("from"));
    return ref.coerceToDescriptorType(code("obj "));
}
function file(path) { return Descriptor.descriptorWithFileURL($.NSURL.fileURLWithPath(path)); }

function run([pidText, bundleId, source, destination, format, operation]) {
    const pid = Number(pidText);
    let worker;
    for (let i = 0; i < 160; ++i) {
        worker = $.NSRunningApplication.runningApplicationWithProcessIdentifier(pid);
        if (!worker.isNil() && worker.finishedLaunching) break;
        delay(0.05);
    }
    if (worker.isNil() || !worker.finishedLaunching || ObjC.unwrap(worker.bundleIdentifier) !== bundleId)
        throw Error("The private ChemDraw process did not start");
    const target = Descriptor.descriptorWithProcessIdentifier(pid);
    function send(eventClass, eventId, params, wait = true) {
        const event = Descriptor.appleEventWithEventClassEventIDTargetDescriptorReturnIDTransactionID(
            code(eventClass), code(eventId), target, -1, 0);
        for (const [key, value] of Object.entries(params))
            event.setParamDescriptorForKeyword(value, code(key));
        const error = Ref();
        const reply = event.sendEventWithOptionsTimeoutError(wait ? 3 : 1, 4, error);
        if (error[0] && !error[0].isNil())
            throw Error(ObjC.unwrap(error[0].localizedDescription) + " (" + error[0].code + ")");
        if (wait) {
            const status = reply.paramDescriptorForKeyword(code("errn")).int32Value;
            if (status) throw Error("ChemDraw " + eventClass + eventId + " (" + status + ")");
            return reply.paramDescriptorForKeyword(code("----"));
        }
    }
    const front = object("docu", "indx", Descriptor.descriptorWithInt32(1));
    function property(owner, key) {
        return send("core", "getd", {"----": object("prop", "prop", type(key), owner)});
    }
    function stageIsFront() {
        try { return ObjC.unwrap(property(front, "file").fileURLValue.path) === source; }
        catch (err) { return false; }
    }
    function requireStage() {
        if (!stageIsFront()) throw Error("The staged reaction is not active in the private ChemDraw process");
    }
    // A newly launched ChemDraw can leave its empty startup window in front of
    // the opened reaction. Only dismiss this process's unmodified, fileless,
    // empty startup document, before opening the user's staged copy.
    worker.activateWithOptions(2);
    delay(0.15);
    try {
        const initialFile = property(front, "file");
        const modified = property(front, "imod").booleanValue;
        const count = send("core", "cnte", {"----": front, kocl: type("Objt")}).int32Value;
        if (initialFile.fileURLValue.isNil() && !modified && count === 0) {
            send("core", "clos", {"----": front, savo: Descriptor.descriptorWithEnumCode(code("no  "))}, false);
            delay(0.15);
        }
    } catch (error) {
        // Some versions start without a document.
    }
    const files = Descriptor.listDescriptor;
    files.insertDescriptorAtIndex(file(source), 1);
    // ChemDraw can create its initial untitled window after acknowledging open.
    // Reopen only this path inside our own process until its window is ready.
    for (let attempt = 0; attempt < 4 && !stageIsFront(); ++attempt) {
        send("aevt", "odoc", {"----": files}, false);
        for (let i = 0; i < 20 && !stageIsFront(); ++i) delay(0.05);
    }
    if (operation === "cleanReaction") {
        const select = object("CmnD", "name", Descriptor.descriptorWithString("selectAll"));
        const clean = object("CmnD", "name", Descriptor.descriptorWithString("cleanReaction"));
        requireStage();
        send("misc", "menu", {"----": select});
        for (let i = 0; i < 25 && !property(clean, "enbl").booleanValue; ++i) delay(0.05);
        if (!property(clean, "enbl").booleanValue) throw Error("ChemDraw disabled Clean Up Reaction");
        requireStage();
        send("misc", "menu", {"----": clean});
    }
    requireStage();
    // ChemDraw can write the file without replying to its save Apple event.
    send("core", "save", {"----": front, kfil: file(destination), fltp: Descriptor.descriptorWithString(format)}, false);
    let lastSize = 0, stable = 0;
    for (let i = 0; i < 100; ++i) {
        const attrs = $.NSFileManager.defaultManager.attributesOfItemAtPathError(destination, null);
        const size = attrs.isNil() ? 0 : Number(attrs.fileSize);
        if (size > 0 && size === lastSize) {
            if (++stable >= 2) return operation;
        } else {
            stable = 0;
        }
        lastSize = size;
        delay(0.1);
    }
    throw Error("ChemDraw did not finish writing its private export");
}
"""


def run_staged(bundle: Path, staged: Path, output: Path, *, clean_reaction: bool = False) -> str:
    """Open an already private copy, dispatch to our child, and reap only that child."""
    info = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    executable = bundle / "Contents/MacOS" / info["CFBundleExecutable"]
    operation = "cleanReaction" if clean_reaction else "export"
    save_type = mac.save_type_for(output)
    with subprocess.Popen(
        [str(executable), "-ApplePersistenceIgnoreState", "YES", "-NSQuitAlwaysKeepsWindows", "NO",
         "-ApplePersistence", "NO"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    ) as worker:
        try:
            completed = subprocess.run(
                ["osascript", "-l", "JavaScript", "-", str(worker.pid), mac.bundle_identifier(bundle),
                 str(staged.resolve()), str(output.resolve()), save_type, operation],
                input=_PID_SCRIPT, capture_output=True, encoding="utf-8", timeout=30, check=False,
            )
            if completed.returncode != 0:
                raise mac._classify(completed.returncode, completed.stderr)
            if completed.stdout.strip() != operation:
                raise mac.MacAutomationError("native_automation_failed", "Missing isolated ChemDraw acknowledgement")
            return operation
        except subprocess.TimeoutExpired as exc:
            raise mac.MacAutomationError("native_timeout", "The private ChemDraw process did not respond in time") from exc
        finally:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    worker.kill()


def export_isolated(source: str | Path, destination: str | Path) -> str:
    bundle = mac.find_application() if mac.is_macos() else None
    if bundle is None:
        raise mac.MacAutomationError("chemdraw_not_found", "ChemDraw for macOS was not found")

    def run(staged: Path, output: Path) -> None:
        if staged.suffix.lower() in {".cdx", ".cdxml"}:
            mac.substitute_missing_fonts(staged)
        run_staged(bundle, staged, output)

    destination = Path(destination).expanduser().resolve()
    with native_resource_lock("chemdraw_com", 30):
        native_io.bridge_file(source, destination, run, output_kind=destination.suffix.lower().lstrip("."))
    return str(destination)
