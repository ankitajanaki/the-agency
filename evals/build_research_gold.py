"""Build the Customer Researcher gold set: evals/research_gold.jsonl.

The questions are hand-written below. Their relevant documents come from the labels the corpus
generator planted (data/research/corpus_labels.json), so the gold set stays correct if the corpus
is regenerated. Review the output file by hand: each line is one question.

Categories:
  keyword     uses the same distinctive words as the documents (BM25 should do well)
  paraphrase  says it differently, no shared keywords (vectors should do well)
  theme       a recurring theme planted in many documents (recall@5 here = precision of the top 5)
  filtered    run with metadata filters; relevant = theme docs inside the filter

Run:  uv run evals/build_research_gold.py
"""

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = json.loads((ROOT / "data" / "research" / "corpus_labels.json").read_text())
DOCS = {json.loads(l)["doc_id"]: json.loads(l) for l in open(ROOT / "data" / "research" / "corpus.jsonl")}

# (question, category, needle or theme keys, filters)
QUESTIONS = [
    ("Did we run out of oat milk at any event?", "keyword", ["oat_milk_ran_out"], None),
    ("Lactose-intolerant guests couldn't get a non-dairy latte at one of our events. What happened?", "paraphrase", ["oat_milk_ran_out"], None),
    ("Was the card machine or payment terminal down at the opening party?", "keyword", ["card_reader_down"], None),
    ("Could people pay with their phones or cards on opening day?", "paraphrase", ["card_reader_down"], None),
    ("What did people say about the Halloween costume run?", "keyword", ["halloween_costume_run"], None),
    ("Did runners dress up for the spooky-season jog?", "paraphrase", ["halloween_costume_run"], None),
    ("Are there complaints about having only one bathroom?", "keyword", ["one_restroom"], None),
    ("Is there enough toilet capacity when the place is packed?", "paraphrase", ["one_restroom"], None),
    ("What do people say about the Finish Line Tonic?", "keyword", ["finish_line_tonic"], None),
    ("Feedback on the fizzy citrus coffee drink", "paraphrase", ["finish_line_tonic"], None),
    ("Have neighbors complained about late-night noise?", "keyword", ["neighbor_noise"], None),
    ("Are people who live near the café bothered by the crowd after the DJ nights?", "paraphrase", ["neighbor_noise"], None),
    ("Do parents want a stroller-friendly or kids' fun run?", "keyword", ["kids_family_run"], None),
    ("Would moms and dads with toddlers join a jog they could bring the little ones to?", "paraphrase", ["kids_family_run"], None),
    ("Are students asking for a student discount?", "keyword", ["student_discount"], None),
    ("Do people on a tight budget from the university want cheaper prices?", "paraphrase", ["student_discount"], None),
    ("Do pour-overs take too long during the morning rush?", "keyword", ["pour_over_slow"], None),
    ("Is hand-brewed filter coffee too slow for commuters?", "paraphrase", ["pour_over_slow"], None),
    ("Is there a ramp for wheelchair users?", "keyword", ["wheelchair_step"], None),
    ("Can people with mobility issues or strollers get through the front door?", "paraphrase", ["wheelchair_step"], None),
    ("What do customers think of the cardamom bun?", "keyword", ["cardamom_bun"], None),
    ("Which spiced pastry do guests love?", "paraphrase", ["cardamom_bun"], None),
    ("Was it too dark to read the menu on Friday nights?", "keyword", ["too_dark_menu"], None),
    ("Could guests see what drinks were available during the evening sets?", "paraphrase", ["too_dark_menu"], None),
    ("Did anyone suggest handing out earplugs?", "keyword", ["earplugs_quiet_room"], None),
    ("Do guests want somewhere calmer to escape the speakers?", "paraphrase", ["earplugs_quiet_room"], None),
    ("Are loyalty points missing in the rewards app?", "keyword", ["loyalty_points_missing"], None),
    ("Did people who joined the rewards program get credit for their purchases?", "paraphrase", ["loyalty_points_missing"], None),
    ("Is there a bag drop or somewhere to leave keys during the run?", "keyword", ["bag_check"], None),
    ("Where can runners stash their belongings while they're out on the loop?", "paraphrase", ["bag_check"], None),
    ("Was there water for runners at the finish?", "keyword", ["no_water_station"], None),
    ("Were people thirsty with nothing to drink when they got back from the 5K?", "paraphrase", ["no_water_station"], None),
    ("Did the tent leak in the rain at the second pop-up?", "keyword", ["popup_rain_tent"], None),
    ("How did bad weather affect one of the pre-opening events?", "paraphrase", ["popup_rain_tent"], None),
    ("Do cyclists want a bike rack out front?", "keyword", ["bike_rack"], None),
    ("Is there decaf for evening events?", "keyword", ["decaf_at_night"], None),
    ("Do night-time guests want drinks that won't keep them awake?", "paraphrase", ["decaf_at_night"], None),
    ("Is the matcha latte too sweet?", "keyword", ["matcha_too_sweet"], None),
    ("Should we partner with a local running store?", "keyword", ["running_store_collab"], None),
    ("Ideas for teaming up with a neighborhood sneaker and gear shop", "paraphrase", ["running_store_collab"], None),
    ("Is the run club pace too fast for beginners?", "theme", ["pace_too_fast"], None),
    ("What do customers think of the espresso?", "theme", ["great_espresso"], None),
    ("How long did people wait in line at the grand opening?", "theme", ["long_line_opening"], None),
    ("Do people want more run times or a second weekly run?", "theme", ["more_run_times"], None),
    ("Is the music too loud to have a conversation at the DJ nights?", "theme", ["music_too_loud"], None),
    ("Is it a good place to work on a laptop?", "theme", ["seating_laptop", "wifi_slow"], None),
    ("What did attendees think of the music?", "filtered", ["music_too_loud", "dj_praise", "sound_quality"], {"campaign_id": ["CMP-04"]}),
    ("What did people complain about?", "filtered", ["long_line_opening", "music_too_loud", "price_high", "pastries_sold_out", "oat_milk_ran_out", "card_reader_down", "wheelchair_step", "matcha_too_sweet", "earplugs_quiet_room"], {"event_id": ["EVT-004"]}),
    ("What did runners enjoy?", "filtered", ["run_leader_praise", "run_community", "great_espresso", "cozy_vibe", "friendly_staff", "halloween_costume_run", "finish_line_tonic", "cardamom_bun"], {"campaign_id": ["CMP-03"]}),
    ("What did reviewers say about waiting?", "filtered", ["long_line_opening", "post_run_coffee_wait", "pour_over_slow"], {"doc_type": ["review"]}),
    ("Was the run leader good?", "filtered", ["run_leader_praise"], {"campaign_id": ["CMP-03"]}),
]


def allowed(doc, f):
    if not f:
        return True
    return all(doc[k] in v for k, v in f.items())


def main():
    out = ROOT / "evals" / "research_gold.jsonl"
    with open(out, "w") as fh:
        for n, (q, cat, keys, filters) in enumerate(QUESTIONS, 1):
            rel = set()
            for k in keys:
                rel |= set(LABELS["needles"].get(k, [])) | set(LABELS["themes"].get(k, []))
            rel = sorted(d for d in rel if allowed(DOCS[d], filters))
            assert rel, f"no relevant docs for {q}"
            fh.write(json.dumps({"qid": f"R{n:02d}", "question": q, "category": cat, "filters": filters,
                                 "labels": keys, "relevant_doc_ids": rel}) + "\n")
    print(f"Wrote {len(QUESTIONS)} questions to {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
