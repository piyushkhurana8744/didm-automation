"""A trainee can make their agent forget earlier knowledge."""
from tests.test_agents import world  # noqa: F401
from tests.test_saas import saas  # noqa: F401


def test_trainee_can_make_agent_forget_old_knowledge(world):
    from tests.test_agents import publish_agent, assign
    from app.saas.models import TraineeAgentTrainingProfile
    from app.saas.training import personal_training_context
    from app.db import SessionLocal
    from sqlalchemy import select
    a = world.a
    agent, _ = publish_agent(a)
    assert assign(a, a.owner, [agent], [a.user_id("trainee@alpha.in")]).status_code == 201
    base = f"{a.base}/my/agents/{agent}/training-profile"
    assert a.trainee.post(base + "/text", {"title": "Old", "text": "Batch starts 20 Dec"}).status_code == 201
    assert a.trainee.post(base + "/text", {"title": "Older2", "text": "Fees 40k"}).status_code == 201
    replaced = a.trainee.post(base + "/text", {"title": "New", "text": "Batch starts 28 Dec", "replace": True})
    assert replaced.status_code == 201, replaced.text
    assert [x["title"] for x in replaced.json()["sources"]] == ["New"]
    with SessionLocal() as db:
        row = db.scalars(select(TraineeAgentTrainingProfile)).one()
        context = personal_training_context(row)
    assert "28 Dec" in context and "20 Dec" not in context and "Fees 40k" not in context
    assert "forget" in context
    assert a.trainee.post(base + "/text", {"title": "Extra", "text": "x"}).status_code == 201
    cleared = a.trainee.delete(base + "/sources")
    assert cleared.status_code == 200 and cleared.json()["sources"] == []
    assert a.trainee2.delete(base + "/sources").status_code == 404
