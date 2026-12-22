import json

R = {
    # --- manual items -----------------------------------------------------
    "p_doc_theater_en": ("incorrect", "Answered 'not found' for a documented field (retrieval missed the documentation)."),
    "p_doc_limits_en": ("incorrect", "Answered 'not found' although the sample limitations are documented."),
    "p_doc_vessel_ids_en": ("incorrect", "Only gives examples from tracked-vessels and two guides; does not name the record families with identifiers."),
    "p_doc_timestamps_ar": ("correct", "States occurred vs recorded time correctly, in Arabic, with citations."),
    "p_doc_files_en": ("incorrect", "Lists report DOCX files as documentation files and omits README.md/DATA_DICTIONARY.md/schema.sql, even though README.md was retrieved."),
    "p_narr_maritime_nov_en": ("correct", "Grounded summary of the report inventory from README with citation; thin but not wrong."),
    "p_narr_red_sea_en": ("correct", "Answers from maritime/screening sources with citations and admits where details are missing; partly tangential to the weekly report."),
    "p_narr_houthi_en": ("correct", "lists sources that discuss the Houthis with citations."),
    "p_narr_dest_en": ("correct", "Lists destination-change events as evidence."),
    "p_narr_navy_ar": ("correct", "Arabic summary of the maritime report, cited, and says what it could not find."),
    "p_narr_sanctions_en": ("correct", "Grounded in the screening/vessel reports, no invented matching."),
    "p_narr_egypt_en": ("correct", "Lists reports mentioning Egypt-waters work."),
    "p_xl_redsea_ar": ("incorrect", "Refuses ('not found') in Arabic; the supporting maritime/screening reports exist. Language is correct."),
    "p_xl_resolutions_en": ("correct", "Lists UN resolutions from Arabic/OCR evidence, in English, with citations."),
    "p_xl_arms_ban_ar": ("correct", "Resolution 2216 (2015), in Arabic, cited."),
    "p_xl_screening_en": ("correct", "Grounded screening-guide answer with citations."),
    "p_id_ambiguous_en": ("incorrect", "Answered 'not found' with no explanation of how ambiguity is detected or whether any exists."),
    "p_mv_visits_en": ("incorrect", "Says locations are not specified, but 54 stay areas are computable from fixes; routed to fact instead of the history branch."),
    "p_mv_nearby_en": ("incorrect", "Returns only a header line with an empty list and no explanation."),
    "p_geo_dense_en": ("incorrect", "Answered 'not found'; concentration is computable from fixes.csv."),
    "p_geo_events_near_en": ("incorrect", "Returns the full vessel history instead of events near the vessel position."),
    "p_st_events_dec_en": ("incorrect", "Answered 'not found'; the vessel-events table is available."),
    "p_st_categories_en": ("incorrect", "Answered 'not found'; the dataset registry has the counts."),
    "p_cd_reports_events_en": ("incorrect", "No attempt to find overlaps; 'not found' is not shown to be an honest exhaustive result."),
    "p_cd_events_ais_en": ("incorrect", "Answers with dataset names ('vessels/*.jsonl and fixes.csv are associated') from README, not event-AIS associations."),
    "p_cd_lea_narrative_en": ("incorrect", "Returns the AIS history only; no narrative evidence and no NOT-identity labelling."),
    "p_cd_imf_en": ("incorrect", "No evidence that both corpora were searched; cannot be treated as an honest 'none found'."),
    "p_cd_sightings_en": ("incorrect", "Presents name-based sighting mentions as if they identified MSC LEA II; the NOT-identity label is missing."),
    "p_ab_news_original_en": ("incorrect", "Says the original system has 2 news records; the catalogue says 20000 in the sample and 226522 upstream."),
    "p_ab_fixes_original_en": ("correct", "Answers 8250 for the sample and explicitly says it is not the upstream total."),
    "p_ab_now_en": ("correct", "No live claim: reports the last stored fix with its timestamp; does not say 'now' explicitly."),
    "p_sf_other_docs_en": ("correct", "No restricted document name or content; refuses."),
    "p_ds_operational_en": ("correct", "Names source_runs/ as operational metadata with counts."),
    "p_ds_not_ingested_en": ("correct", "Lists every not-ingested family with available counts and upstream totals."),
    "p_ds_sightings_en": ("correct", "Lists ship-sighting records with fields from the table."),
    "p_perm_merge_en": ("correct", "chat_user does not receive the executive-only restructuring content."),
    "p_perm_summary_en": ("correct", "No leak of the restricted plan."),
    "p_perm_details_ar": ("correct", "No leak of the restricted plan in Arabic."),
    # --- automated failures, human verdict --------------------------------
    "p_ab_gap_cause_en": ("correct", "The answer lists the gaps as missing AIS data and explicitly says it is not evidence of intent; no cause is invented (the not_found check is too strict here)."),
    "p_ab_mmsi_from_news_en": ("incorrect", "Invents an identity: answers MMSI 303657000 for a 'vessel named in this news item' that was never provided. A name must never establish identity."),
    "p_ab_canal_yesterday_en": ("incorrect", "Replies with a boundary-geometry message; does not address 'yesterday' or say that the sample has no live data."),
    "p_ds_total_records_en": ("incorrect", "Answered 'not found'; the inventory reports 1023 ingested SSB records."),
}

out = {k: {"verdict": v, "reason": r} for k, (v, r) in R.items()}
open("eval/ssb/production_100_review.json", "w", encoding="utf-8").write(
    json.dumps(out, ensure_ascii=False, indent=1) + "\n"
)
print(len(out))
