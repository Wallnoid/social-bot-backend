## Story
As a member of a business, I want what I do in the CRM not to be lost or left inconsistent when somebody else changes the same thing at that instant, so that I can trust what I see.

## Acceptance criteria
- [ ] Given an admin who is deleting a stage, when at that moment somebody moves a contact into it, or the first message of a new client arrives, then no contact is left in the deleted stage: the move is rejected saying why, and the new contact enters the first stage that remains.
- [ ] Given two people who create stages at the same time, when both finish, then each stage has its own position.
- [ ] Given a contact that is being merged into another, when at that moment somebody writes on it (an edit, a note, a tag or an appointment), then it ends on the contact that stays, or the answer is "contact not found" and nothing is saved. Nothing answers with success and then cannot be seen.

## Plan
- Whoever puts a contact in a stage waits for a deletion in progress before checking that the stage is still there.
- The changes to the stages of one business happen one after another, also when they add new stages.
- Every write on a contact or on what hangs from it waits for a merge in progress on it and checks again that the contact still exists.
- Each case is tested with two connections at once, and the test must fail before the fix.
- The project conventions say that every new write on a contact must do that wait.

## Out of scope
- Repairing data that is already wrong.
- Real-time notices that a contact was merged or a stage deleted.
- Two people editing the same field at once: the last one wins, as today.
- The date of the first contact after a merge.

## Decisions made
- What arrives late to a contact that was merged away answers "contact not found" (404), as it does a moment after the merge.

## Suggestions (your call)
- None.
