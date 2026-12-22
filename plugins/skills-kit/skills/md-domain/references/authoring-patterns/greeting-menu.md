# Greeting menu format

The bare-invocation greeting menu derived from the sub-area registry defined in [area-ownership.md](area-ownership.md).

When the user invokes a document's owner with no follow-up request, the system can derive a greeting menu directly from the sub-area registry. The menu shape:

```
How can I help you with <area>?
 - <sub-area-A description> (`<invocation> <keyword>`)
 - <sub-area-B description> (`<invocation> <keyword>`)
 - ...

Or can I help you with something else?
```

Each menu line shows the sub-area's description and a representative keyword the user can use to dispatch directly. The menu lists every registered sub-area. It does not show operations tables, references, or other detail -- the menu is the entire response, and the user picks next.

The menu format is markdown text (priming the user); the underlying registry is embedded YAML (structured for routing). Both surfaces carry the same content, expressed at different audiences -- the menu for the human user, the registry for the agent's routing logic.
