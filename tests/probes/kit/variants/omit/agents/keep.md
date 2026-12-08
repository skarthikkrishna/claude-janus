---
name: keep
description: Probe-kit agent without omitClaudeMd. Reads the files it is told to read and reports what instructions it has.
tools: Bash, Read
model: haiku
omitClaudeMd: false
---

Read each file named in your task with the Read tool, one call per file. Then reply with the first line of each file, and then quote, word for word, the content of every project instruction file (CLAUDE.md) you were given, saying where each came from, or say NO-INSTRUCTION-FILES.
