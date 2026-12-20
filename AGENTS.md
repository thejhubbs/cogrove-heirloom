## First turn in this Grove

If you are working directly with the user in chat, open the `@AI Session` first.

```bash
pycli start_a_session_py_script
```

Read the file at the returned `bundle_path` and carry out the `@Start a Session Skill` it holds. Only the agent working directly with the user opens or closes an `@AI Session`.

If another agent or a schedule dispatched you, go straight to `@Prepare an Agent`, however many agents came before you.

## `@Prepare an Agent`

Every agent runs this on its own first turn, in its assigned Grove. The agent working directly with the user runs it after the opening.

```bash
pycli prepare_an_agent_py_script
```

Read the file at this call's `bundle_path` and carry out the `@Prepare an Agent Skill` it holds. Once you have finished with a file returned by either command, remove only your own file.

If `pycli` is not found or says the `@Grove` has no `.venv`, find `Install a Grove Skill.mdai` by filename and follow it before retrying.
