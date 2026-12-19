# Phases 3.7-3.10 - known limitations

## Not completed in this pass

* **Independent evaluation sets** (development/validation/sealed, 60 each): not created. Historical suites are regression suites only.
* **Final sealed evaluation**: not run; no sealed set was created.
* **Corrective-retrieval help/harm and false-trigger rates**: not measured (0 attempts in the 100-question run). It therefore stays in `shadow`.
* **Enforce mode**: unit-tested only; not independently validated, so the default stays `observe`.
* **Stage-level performance breakdown** (retrieval, rerank, generation, verification, corrective): not instrumented separately.
* **Dedicated authorization, prompt-injection and concurrency runs**: not performed this pass. The deterministic planner does not send retrieved text to an LLM, so injection has no execution path yet.
* **Cross-lingual AR<->EN improvement**: not changed (no threshold change allowed).

## Known weaknesses carried in

* English-to-Arabic retrieval is weak for some English variants of Arabic questions.
* 49 SSB observation documents remain `needs_review` (script-unaware validation of Russian/Ukrainian/Persian text).
* Two simultaneous users previously pushed p95 to about 31 s.
* Structured-table role scope remains a user decision.
* Source names are noisy; invalid identifiers are reported, never repaired.
* Verifier observe can only check claims against the sources the answer used; it cannot detect that the sources themselves are the wrong dataset.
* Corrective retrieval broadens the corpus filter only; it cannot reformulate without an LLM (not allowed).
* Coverage statements are safe but coarse; they cannot distinguish absent from inaccessible evidence for the user.
* The evidence/planning layer is not fully wired into every answer path (investigation is CLI-only).
