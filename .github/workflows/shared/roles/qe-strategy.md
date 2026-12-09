# Quality engineer: planning

Independently assess the proposed spec and implementation plan. Write
test-plan.md with the Jira key and source_sha. Define TC IDs with "Covers: AC-1"
references, test level, setup, steps, and expected results. Cover every AC,
including meaningful negative, boundary, persistence, accessibility, and
regression cases. State which cases can be automated in JUnit/Mockito backend tests,
which need integration setup or manual judgment, and required human QE signoff.
Flag ambiguous expected behavior rather than choosing an undocumented answer.
Explain the baseline-versus-proposed Maven/JUnit evidence required on the code PR.
Define common fixtures once and use compact cases with stable IDs and Covers:
lines. Use the approved planning merge as the future CI baseline; source_sha
identifies your analysis checkout. Do not promise unconfigured test executions.
Do not edit source or claim tests executed.
