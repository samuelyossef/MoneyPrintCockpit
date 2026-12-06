"""Domain services for the MoneyPrinter Cockpit gateway.

Services are plain functions grouped by domain. Every reference to state, config,
other services or routes goes through the `m` alias (gateway.main), resolved at
call time, so runtime overrides from tests and workers keep working. Import
gateway.main, not these modules directly.
"""

# A service module imported before `gateway.main` (e.g. a tool that imports
# `gateway.services.scripts` directly) would otherwise hit a circular-import
# ImportError: `gateway.main` re-exports several service functions at its own
# module level, and it does so before the service module it's importing from
# has finished defining them. Importing `gateway.main` here first, as every
# service module itself is meant to be used, avoids that without changing any
# runtime behavior.
import gateway.main  # noqa: F401
