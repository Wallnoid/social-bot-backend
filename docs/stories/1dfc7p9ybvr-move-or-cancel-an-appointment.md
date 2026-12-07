## Story
As a member, I want to move or cancel an appointment, so that the agenda stays true when plans change.

## Acceptance criteria
- [ ] Given an appointment of a contact of the business, when a member changes its start, end or note, then the list shows the new values; an end that is not after the start is rejected and nothing changes.
- [ ] Given an appointment, when a member cancels it, then it stays in the contact's list marked as cancelled, with when it was cancelled.
- [ ] Given a cancelled appointment, or one of another business or another contact, when a member tries to change or cancel it, then nothing changes and the answer says why.

## Plan
- An appointment gains the moment it was cancelled; empty means it is still on.
- Two actions on one appointment of a contact: change it (only the fields sent) and cancel it. Any role of the business can use them.
- The "end after start" rule also applies when only one of the two is sent, compared with the one already saved.
- The list keeps returning every appointment, now saying which ones are cancelled.
- The new actions show up in the API documentation and the docs note is updated.

## Out of scope
- Bringing a cancelled appointment back.
- Deleting an appointment.
- A reason for cancelling, a history of the changes, or who made them.
- Google Calendar (#6), working hours and overlap checks (#4, #7), notifications to the client.

## Decisions made
- A cancelled appointment stays visible and marked.
- Moving also allows editing the note.
- Any member can move or cancel, not only who created it; past appointments can be changed too.

## Suggestions (your call)
- None.
