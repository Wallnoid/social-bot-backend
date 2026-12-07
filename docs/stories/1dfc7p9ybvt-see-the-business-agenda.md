## Story
As a member, I want to see the business's agenda by day and week, so that I know what is coming.

## Acceptance criteria
- [ ] Given appointments of several contacts of the business, when a member asks for the agenda between two moments, then they get every appointment that overlaps that time, ordered by start, each with its contact's id and name; cancelled ones also appear, marked as cancelled.
- [ ] Given appointments of another business, when a member asks for the agenda, then those appointments never appear.
- [ ] Given a request without both moments, with the end not after the start, or covering more than 31 days, when a member asks for the agenda, then nothing is returned and the answer says why.

## Plan
- A new read-only action for the business's agenda takes a start moment and an end moment, each with its time zone; the frontend decides what "today" or "this week" means and sends those moments.
- It returns the appointments that overlap the range: starting before its end and ending after its start, so one that crosses midnight shows on both days.
- Each appointment carries the same fields as in the contact's list, plus its contact (id and name to show).
- No pagination: the 31-day limit keeps the answer small. Any role of the business can use it.
- It shows up in the API documentation and the docs note is updated.

## Out of scope
- A month view or ranges longer than 31 days.
- Filtering by person or contact, or hiding the cancelled ones.
- Free hours and working hours (#4, #7), Google Calendar (#5, #6).
- Changes to the contact's list of appointments (it already exists).

## Decisions made
- The agenda is `GET /api/v1/crm/appointments/?from=...&to=...`.
- Cancelled appointments appear, marked.
- The longest range is 31 days.

## Suggestions (your call)
- None.
