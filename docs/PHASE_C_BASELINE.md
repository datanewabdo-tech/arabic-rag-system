{
  "captured_at": "2026-12-15",
  "branch_before": "fix/accuracy-hardening",
  "source_commit_current_candidate": "fd519ec72ad59b9e7e1f2aa12e05ae4aba6c2ab5",
  "baseline_image": "rag-backend:1.0.6",
  "baseline_image_id": "ec29cf198518",
  "corrective_branch": "fix/phasec-readiness-corrections",
  "sealed_dataset_sha256": {
    "eval/phaseb/sealed_v2.jsonl": "6575DA51AAEE9FAB4440B75DE88A07CA19EC1D68A59C50E57D59275B96C25CD7"
  },
  "readiness_dataset_sha256": {
    "eval/phaseb/readiness_abstention.jsonl": "B36F2FBD5EA34CCFED790AE48BE93F749EAF8F8B3A705FF25841011D369B3D4D",
    "eval/phaseb/readiness_completeness.jsonl": "A1235F1AB8DDBFDEA5EACA969A6A4416BDA47CECEDE5126A2F3B5CE3E94A899A"
  },
  "preserved_results": [
    "eval/phaseb/results/readiness_abstention_1.0.6.json: 9/12",
    "eval/phaseb/results/readiness_abstention_exp.json: 7/12",
    "eval/phaseb/results/readiness_completeness_1.0.6.json: 10/13",
    "eval/phaseb/results/readiness_completeness_exp.json: 11/13",
    "eval/phaseb/results/sealed_compare_1.0.4.json: 3/6",
    "eval/phaseb/results/sealed_compare_1.0.6.json: 4/6",
    "eval/phaseb/results/sealed_compare_exp_1.0.7_candidate.json: 4/6"
  ],
  "diagnostic_traces": [
    "eval/diagnostics/trace_h04.json",
    "eval/diagnostics/trace_h06.json"
  ],
  "uncommitted_files_preserved": [
    "docs/PHASE_B_READINESS_2026-12-15.md",
    "eval/phaseb/readiness_abstention.jsonl",
    "eval/phaseb/readiness_completeness.jsonl",
    "eval/phaseb/run_readiness_eval.py",
    "eval/phaseb/run_sealed_compare.py",
    "eval/phaseb/results/*",
    "tmp_* scratch files"
  ],
  "notes": [
    "No source, dataset, result, database, Qdrant, storage, image, volume, deployment or production configuration was changed while creating this branch.",
    "The sealed set remains immutable and is only run independently at the end."
  ]
}
