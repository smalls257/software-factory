"""The human-review comment is signed as whoever posted it, not always as the factory App."""
from factory.nodes import pull_request_risk_comments as comments


def test_the_comment_carries_the_signature_of_the_identity_that_posts(monkeypatch):
    posted = []
    monkeypatch.setattr(comments, "fetch_installation_token", lambda: comments.Ok("tok"))
    monkeypatch.setattr(comments, "signature", lambda identity, token: f"SIGNED-{identity}-{token}")
    monkeypatch.setattr(comments, "post_issue_comment", lambda repo, n, token, body: posted.append(body))

    comments.post_human_review_comment({"repo": "o/r", "pr_number": 3}, reasons=["big"], risk_score=0.7)

    assert posted[0].rstrip().endswith("SIGNED-primary-tok")
    assert "github.com/apps" not in posted[0]
