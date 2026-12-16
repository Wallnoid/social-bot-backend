## Story
As a business admin, I want to disconnect the Google Calendar, so that the business stops sharing its agenda.

## Acceptance criteria
- [ ] Given a business with its Google Calendar connected, when an admin disconnects it, then the calendar shows as not connected. Social Bot no longer sends appointments to that calendar nor reads its busy times, and Google stops listing Social Bot among the apps with access to that account. The admin can connect it again, with the same account or another.
- [ ] Given a member who is not an admin, when they try to disconnect it, then it is refused and the calendar stays connected.
- [ ] Given that Google does not answer when disconnecting, when an admin disconnects it, then it is disconnected in Social Bot all the same, and its saved key is deleted.

## Plan
- The Google connector of the core learns to withdraw in Google the permission of a connection. It is a new version of the core (0.11.0).
- An endpoint, for admins only, disconnects the calendar of the business. It first asks Google to withdraw the permission, then deletes for good (not the soft delete) the link and the saved key, and answers with the calendar as not connected.
- If Google fails or refuses the withdrawal, it disconnects anyway and logs it.
- The jobs already queued and the free hours find no calendar and do not call Google. This already works that way and is only covered with a test.
- Release the core and use it here.

## Decisions
- The events already in Google stay in that calendar, as when another account is connected (decision 3 of the story of the appointments in Google Calendar). If the business connects the same account again, the next changes update those same events.
- The permission is withdrawn in Google too, not only forgotten here, so the owner of the account no longer sees Social Bot with access.
- Disconnecting a business with no calendar connected answers "not connected" instead of an error, so repeating the action does not fail.
- If another business is connected to the same Google account, the permission is not withdrawn: Google would withdraw it for that business too. Changing to another account withdraws the previous one by the same rule.

## Out of scope
- Warning the business when Google withdraws the permission by itself, for example when it expires after 7 days in "Testing".
- Showing in Social Bot which appointments reached Google.

## Suggestions (your call)
- None: nothing in the code repeats yet that asks for a pattern.
