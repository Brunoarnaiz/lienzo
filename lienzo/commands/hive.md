---
description: Put this session in a Lienzo v2 hive (created if it doesn't exist) — it gets its notes and the list of teammates to talk to
argument-hint: <hive>
allowed-tools: Bash(__LIENZO__ join:*), Bash(__LIENZO__ teammates:*)
---
!`__LIENZO__ join $ARGUMENTS`

The text above is your place in the hive: read it and follow it for the rest of the session.

- If it starts with “COULD NOT JOIN”, tell me in one line what happened and stop.
- If it went well, fill in your notes with what you already know from this conversation (Goal and
  Status; if there is nothing yet, leave them as they are) and answer me in a single line: “in the
  hive ‘<name>’ with N teammates”. Do nothing else.
