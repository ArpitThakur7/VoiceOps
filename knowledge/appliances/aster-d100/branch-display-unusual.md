---
type: troubleshooting_branch
model_id: Aster D100
revision: "1.1"
title: Aster D100 Unusual Display Clarification
description: Asks whether an unusual display on Aster D100 is blank or showing a clock icon before selecting a passage.
tags: [aster-d100, branch, display, blank, clock]
timestamp: 2026-12-11
match_groups:
  - [display, screen]
  - [strange, odd, wrong, unusual]
when_none: []
exclude_if_error_code: true
prompt: Is the display blank, or does it show a clock icon?
prompt_hi: स्क्रीन खाली है या उस पर घड़ी का निशान दिखता है?
choices:
  - aliases: [blank, first]
    target_section: Blank display
  - aliases: [clock, second, timer]
    target_section: Clock icon
---

# Unusual Display Branch

When a caller reports that the Aster D100 display looks unusual without naming an error code, confirm whether the panel is asleep ([Blank display](blank-display.md)) or waiting on a scheduled delay ([Clock icon](clock-icon.md)).
