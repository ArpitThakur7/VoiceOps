---
type: troubleshooting_branch
model_id: Aster D200
revision: "1.0"
title: Aster D200 Noise Source Clarification
description: Distinguishes button/chime noise (covered by Quiet mode) from mechanical washing-cycle noise on Aster D200.
tags: [aster-d200, branch, noise, quiet-mode]
timestamp: 2026-12-11
match_groups:
  - [noise, noisy, sound, loud]
when_none: [button, buttons, beep, beeps, beeping, chime, during, washing, running]
exclude_if_error_code: true
prompt: Do you hear it when pressing a button, or during the wash cycle?
prompt_hi: आवाज़ बटन दबाने पर आती है या धुलाई के दौरान?
choices:
  - aliases: [button, buttons, pressing, beep, beeps, first]
    target_section: Quiet mode
  - aliases: [washing, running, during, wash, cycle, second]
    target_section: null
---

# Noise Source Branch

Routes button beep complaints to [Quiet mode](quiet-mode.md) and flags wash-cycle mechanical noises as unsupported for self-service manual steps.
