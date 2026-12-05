"""Ksenia – a virtual AI puppy assistant for a child (the server package).

Importing this package, or any module in it, has no side effects and there is no module-level
state: the data folder is chosen and created by AppContext.create(), and everything one running
Ksenia owns lives in that context. Modules, from the bottom of the dependency order up:

  paths, network      – folders, certificate info and the last tablet seen
  settings, database  – settings file and SQLite
  auth                – parent PIN and session tokens
  voice               – text-to-speech and speech-to-text services
  limits              – opening hours, daily limit, play time, pauses
  claude, providers   – the prompt, the Claude call and the AI providers
  context             – AppContext, the state of one running app
  conversation        – the chat flow
  reports, pages      – parent panel data, export, connection page
  settings_form       – validating settings saved from the panel
  routes              – the route table: every endpoint and who may call it
  handler             – HTTP plumbing and dispatch
  app                 – servers, HTTPS and startup
"""

VERSION = "2.0"
