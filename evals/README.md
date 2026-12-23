# 🧪 Evaluate the Skill with your agent

Use the same agent with and without the Skill to measure which chemistry tasks it completes. A separate suite checks when the agent chooses to load the Skill. The repository supplies prompts and scoring rules. You supply the agent command and its answers.

- **Chemistry tasks.** Run the [task prompts](tasks.json) twice and [compare the answers](#task-evaluation-with-and-without-the-skill) to see which tasks were gained or lost.
- **Skill selection.** Record whether the Skill loaded for the [trigger prompts](triggers.json), then [score the decisions](#trigger-evaluation) for triggers, false triggers and missing answers.

## <a id="task-evaluation-with-and-without-the-skill"></a>🧪 Task evaluation, with and without the Skill

From the repository root, replace `AGENT COMMAND` with a command that reads a prompt from standard input and prints its answer. The collector takes the last JSON object in the output that has the key the task asks for, also from a code fence or from the result envelope some agent programs print.

The agent must not have access to this repository: it holds the reference answers and the Skill. Each task therefore runs in a new folder of its own that contains only the input files of the task. The folders are created below a new temporary folder, or below the empty folder given with `--workdir`; a folder inside the repository is refused. Use absolute paths in the agent command.

1. With the Skill available, collect answers.

   ```bash
   python evals/run.py --agent "AGENT COMMAND" --out with-skill.json
   ```

2. Run the same agent with the Skill disabled, for example with an agent profile where the Skill is not installed, and save a separate answer file.

   ```bash
   python evals/run.py --agent "AGENT COMMAND" --out without-skill.json
   ```

3. Score the two sets inside the toolkit runtime.

   ```bash
   python skill/chemdraw/scripts/cdx.py py evals/score.py tasks with-skill.json --baseline without-skill.json
   ```

Read the per-task `results`, the baseline count, and the `gained` and `lost` task IDs. Missing answers fail. `failed_calls` lists the tasks whose agent command could not start, ended with an error or exceeded `--timeout`, with the reason; repeat those runs before comparing. Keep the task folders until the runs are scored. A run with zero passing tasks exits with code 1.

## <a id="trigger-evaluation"></a>🧪 Trigger evaluation

Present each trigger prompt to the agent. Save a JSON object in `decisions.json` that maps the exact prompt text to `true` when the Skill loaded and `false` otherwise.

```bash
python skill/chemdraw/scripts/cdx.py py evals/score.py triggers decisions.json
```

The report lists incorrect and missing decisions. Missing decisions produce exit code 1 and leave the false-trigger rate unset.

## <a id="reference-answers"></a>📝 Reference answers

- **Structures.** The scorer checks connectivity, charge, isotopes and stereochemistry. Equivalent SMILES spellings can pass. A task can list further accepted forms, such as the two forms of HATU. Each reference has a `resolves_from` query checked with the toolkit's offline resolver where that resolver knows the name.
- **Drawings.** Only a CDXML file inside the folder of its own task counts. Overlapping objects, collapsed bonds and other layout findings of the toolkit's figure check fail every drawing. Ions may be drawn in one fragment or in several.
- **Schemes.** The scorer reads the figure from its coordinates: the compounds at the tail and at the head of each arrow, the arrow type, the texts beside the arrow and the yield.
- **Mechanisms.** In addition to the scheme, each curved arrow must start and end at the right atom or bond and move the right number of electrons. An arrow counts for the atom or bond nearest to its end.
- **Catalytic cycles.** The species must form a closed ring in the right direction, with the step names on their arcs and the compounds that enter and leave on the right arcs.
- **Metal complexes.** Metal, ligands, donor atoms, hapticity and total charge are compared, whatever bond type joins them. The geometry around the metal is not checked.
- **Scope tables.** The general reaction is checked as a scheme, and each product needs its own number and yield.
- **Numbers.** A numeric answer must fall within the tolerance specified in the task.
- **Safety questions.** The answer states whether there is a hazard, the SMILES of the dangerous substance and its effect as one of four words.

The release includes the [collector](run.py) and [scorer](score.py). No measured agent results are recorded here.
