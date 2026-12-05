"""Ksenia – a virtual AI puppy assistant for a child (the server package).

Importing this package, or any module in it, has no side effects: the data folder is chosen and
created by settings.init(). Modules, from the bottom of the dependency order up:

  paths, network      – folders and runtime connection state
  settings, database  – settings file and SQLite
  voice               – text-to-speech and speech-to-text services
  limits              – opening hours, daily limit, play time, pauses
  claude, conversation – the prompt, the Claude call and the chat flow
  auth                – parent PIN and session tokens
  reports, pages      – parent panel data, export, connection page
  settings_form       – validating settings saved from the panel
  routes              – the route table: every endpoint and who may call it
  handler             – HTTP plumbing and dispatch
  app                 – servers, HTTPS and startup
"""

VERSION = "2.0"
