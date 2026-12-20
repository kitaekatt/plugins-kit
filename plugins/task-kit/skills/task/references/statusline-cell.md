# Statusline cell

When claude-ui-kit is installed, task-kit adds a cell at the far right of its
status bar naming the task the session works: the task folder name plus its
status, for example `better-statusbar [active]`. `task.py work` writes a
pointer file `<task-kit data dir>/statusline/<session id>`; `sessions release`
removes it. A bootstrap script copies `statusline/segment.sh` to claude-ui-kit's
`segments/99-task.sh` (the `99-` prefix sorts it last). The segment needs `jq`
(`BOOTSTRAP_BIN_JQ` overrides the probe; set but empty declares no jq) and
shows nothing for a session with no pointer. Compaction keeps the cell and the
registration, because the session still works the task; the SessionStart
`compact` hook gives the compacted conversation one line naming each task
folder it holds. `/clear` drops it: the SessionStart `clear` hook releases
every registration of the cleared session's process and removes its pointer,
since the agent is no longer working the task. `/task work` again registers it
and restores the cell.

The setting `statusline: {cell: false}` in `~/.claude/task.local.yaml` turns
the cell off (default true). On the next bootstrap pass the installer removes
a `99-task.sh` it installed and logs the removal; a `99-task.sh` it did not
install is left alone. `plugins/task-kit/statusline/install_segment.py`
reports `FAILED` and changes nothing for an unknown key or non-boolean value.
