## Looking into this repository from a link

If someone sent you the link to look into setup, see [Plant One](README.md#plant-one) and `@Inspect the Heirloom Skill` there. The commands below are for work in a chosen Grove. You can inspect the files and discuss setup before running anything.

## First turn in this Grove

If another agent or a schedule dispatched you, go straight to `@Prepare an Agent`, however many agents came before you. Only the agent working directly with the user opens or closes an `@AI Session`.

If you are working directly with the user in chat, take these steps in order.

### Open the `@AI Session`

```bash
pycli start_a_session_py_script
```

The returned `bundle_path` names the report of this opening. Leave the report for the last step.

### Prepare

Run `@Prepare an Agent`, so that you know how to work here before you act on the report.

### Settle the report

Read the report and carry out the `@Start a Session Skill` it holds. Remove the report once everything in it is settled.

If the install is too broken for `@Prepare an Agent` to run, take this step first and then prepare.

## `@Prepare an Agent`

Every agent runs this on its own first turn, in its assigned Grove.

```bash
pycli prepare_an_agent_py_script
```

Read the file at this call's `bundle_path` and carry out the `@Prepare an Agent Skill` it holds. Remove the file once you have finished with it.

Other agents keep files like these in the same folder. Remove only your own.

If `pycli` is not found or says the `@Grove` has no `.venv`, find `Install a Grove Skill.mdai` by filename and follow it before retrying.
