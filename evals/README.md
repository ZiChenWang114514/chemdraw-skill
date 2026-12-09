# 🧪 Evaluate the Skill with your agent

Use the same agent with and without the Skill to measure which chemistry tasks it completes. A separate suite checks when the agent chooses to load the Skill. The repository supplies prompts and scoring rules. You supply the agent command and its answers.

- **Chemistry tasks.** Run the [task prompts](tasks.json) twice and [compare the answers](#task-evaluation-with-and-without-the-skill) to see which tasks were gained or lost.
- **Skill selection.** Record whether the Skill loaded for the [trigger prompts](triggers.json), then [score the decisions](#trigger-evaluation) for triggers, false triggers and missing answers.

## <a id="task-evaluation-with-and-without-the-skill"></a>🧪 Task evaluation, with and without the Skill

From the repository root, replace `AGENT COMMAND` with a command that reads a prompt from standard input and prints a single-line JSON answer. Give the agent a writable directory for drawing tasks. The collector accepts the last output line that parses as a JSON object.

1. With the Skill available, collect answers.

   ```bash
   python evals/run.py --agent "AGENT COMMAND" --out with-skill.json
   ```

2. Run the same agent with the Skill disabled, for example with an agent profile where the Skill is not installed, and save a separate answer file. Each drawing answer gives the path of its CDXML file under the `cdxml` key, so have the agent save the drawings of each run in its own folder, such as `drawings/with-skill/` and `drawings/without-skill/`.

   ```bash
   python evals/run.py --agent "AGENT COMMAND" --out without-skill.json
   ```

3. Score the two sets inside the toolkit runtime.

   ```bash
   python skill/chemdraw/scripts/cdx.py py evals/score.py tasks with-skill.json --baseline without-skill.json
   ```

Read the per-task `results`, the baseline count, and the `gained` and `lost` task IDs. Missing answers fail. A run with zero passing tasks exits with code 1.

## <a id="trigger-evaluation"></a>🧪 Trigger evaluation

Present each trigger prompt to the agent. Save a JSON object in `decisions.json` that maps the exact prompt text to `true` when the Skill loaded and `false` otherwise.

```bash
python skill/chemdraw/scripts/cdx.py py evals/score.py triggers decisions.json
```

The report lists incorrect and missing decisions. Missing decisions produce exit code 1 and leave the false-trigger rate unset.

## <a id="reference-answers"></a>📝 Reference answers

- **Structures.** The scorer checks connectivity, charge, isotopes and stereochemistry. Equivalent SMILES spellings can pass. Each reference has a `resolves_from` query checked with the toolkit's offline resolver.
- **Drawings.** The scorer opens the saved CDXML and compares the compounds and their counts with the reference.
- **Numbers.** A numeric answer must fall within the tolerance specified in the task.
- **Safety questions.** The text must mention at least one term from every required group.

The release includes the [collector](run.py) and [scorer](score.py). No measured agent results are recorded here.
