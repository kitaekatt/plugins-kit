# CLAUDE.md

## What this plugin is

**yaml-data-editor-kit** is a LIBRARY, not a tool. It ships a Python package
(`lib/yaml_data_editor_kit/`); the web editor surface belongs to Databench
(see `editor/` below). It has no standalone skill or command surface of its
own -- it exists to be consumed by a project through the packages below.

## The profile boundary

This plugin defines a project-independent YAML schema dialect: a way to
declare types, shapes, and constraints in YAML. It DEPENDS ON no
vocabulary belonging to any consuming project: no project-specific noun
is hardcoded in this plugin's code, and no construct in the schema
grammar is named for, shaped around, or meaningful only to one project's
data. The test is substitution -- rename every noun in a consuming
project's profile and the kit behaves identically.

**Illustrative examples ARE permitted**, in the dialect documentation and
in test fixtures, and are usually drawn from the motivating corpus
because a construct is easier to judge against real data than against
`foo.bar`. An example noun is not a dependency; it is documentation of a
shape. What is forbidden is the kit KNOWING that noun -- branching on it,
defaulting to it, or requiring it to exist.

A consuming project supplies a **profile**: a document written *in* the
dialect this plugin defines, naming that project's own types and fields.
The profile lives in the consuming project, not here. This plugin never
reads, imports, or hardcodes a profile -- it only interprets the dialect a
profile is written in.

## The file seam

The editor (node-side, browser-facing) and the dispatcher (Python, this
package) never call each other directly -- no shared process, no RPC, no
in-memory handoff. They meet only at files on disk -- the corpus, the
comment store, and a dispatch request. This is what "everything is data"
means operationally: it keeps the two sides independently testable and
independently deployable, and keeps the Python side free of any UI
framework dependency.

## The four packages

Must read when editing or adding to a package: [docs/packages.md](docs/packages.md).
`dispatch/` is the only package that imports llm-kit. `editor/` is Databench's boundary:
grow no editor there; add to `schema/` or `comments/` instead.
