"""Rule-based topic analytics; all values are calculated from stored attempts."""


def performance_label(percentage):
    if percentage < 60:
        return "Needs Practice"
    if percentage < 80:
        return "Improving"
    return "Strong"


def summarize_topics(topic_rows):
    """Convert aggregated DB rows into topic summaries with attempt trends."""
    summaries = []
    for row in topic_rows:
        scores = [item["percentage"] for item in row["attempts"]]
        latest = scores[-1] if scores else None
        previous = scores[-2] if len(scores) > 1 else None
        summaries.append({
            "id": row["id"], "name": row["name"], "subject": row["subject"],
            "description": row["description"], "guidance": row["guidance"],
            "attempts": len(scores), "latest": latest, "previous": previous,
            "change": round(latest - previous, 1) if latest is not None and previous is not None else None,
            "status": performance_label(latest) if latest is not None else "Not attempted",
        })
    return summaries


def recommendation_for(topic):
    """Build a practical recommendation using topic guidance and score bands."""
    if topic["latest"] is None:
        return None
    if topic["latest"] < 60:
        lead = f"Your performance in {topic['name']} needs improvement."
        action = "Review the fundamentals, work through the practice steps below, then retake the quiz."
    elif topic["latest"] < 80:
        lead = f"You are making progress in {topic['name']}."
        action = "Review any missed questions and strengthen the concepts listed below before another attempt."
    else:
        lead = f"You are strong in {topic['name']}."
        action = "Keep your understanding fresh with occasional review and try a more challenging topic next."
    if topic["change"] is not None:
        trend = " Your latest score improved." if topic["change"] > 0 else " Your latest score declined." if topic["change"] < 0 else " Your score was unchanged."
    else:
        trend = ""
    return {"topic": topic, "lead": lead, "action": action, "trend": trend,
            "steps": [part.strip() for part in topic["guidance"].split("|") if part.strip()]}
