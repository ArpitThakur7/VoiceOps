# Held-out voice calls

Freeze v1 against agent revision `cc8cbc4` before scoring or tuning. Each JSON entry is
one fresh English call. Play every listed utterance in order. The two canonical confirmation
phrases intentionally follow the product's consent contract. Keep this corpus outside prompts,
routing rules and model training. Use separate development calls for fixes. After reviewing
v1 failures, report later v1 scores as regression results and use a new blind set for generalization.

A reviewed case begins with a real, unconfirmed proposal prepared through the screen endpoints
for the first displayed slot. Other calls start with an empty session. Each case grants zero
booking writes except the final spoken confirmation of a book case, which grants one creation
for the reviewed slot, appliance and area. Transfers must have a durable voice-originated
handoff. A reviewed transfer must carry the original proposal. Calls requesting availability
must display matching slots, fee questions must produce a grounded fee, and an out-of-coverage
request must be declined. Withheld consent must clear the pending proposal. A confirmation
without an offer must leave the call without a proposal or booking. Each case requires a
transcribed caller turn and a completed spoken response or a successful handoff.
