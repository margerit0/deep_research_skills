"""Run research jobs in an independent process using the Atlas submission journal."""

import argparse
import asyncio
import logging

from dotenv import load_dotenv

from deep_research.research_tasks import ResearchTasks
from deep_research.research_worker_queue import LEASE_SECONDS, POLL_SECONDS, abandon, claim_next, renew
from deep_research.submission_journal import SubmissionConflict, get_submission_journal
from deep_research.workflow_contract import log_node_failure

logger = logging.getLogger(__name__)


async def _renew_lease(journal, job_id):
    while True:
        await asyncio.sleep(LEASE_SECONDS / 3)
        if not await asyncio.to_thread(renew, journal, job_id):
            raise SubmissionConflict("research_worker_lease_lost")


async def run_one(journal, execute):
    job = await asyncio.to_thread(claim_next, journal)
    if job is None:
        return False
    try:
        record = journal.get(job["thread_id"], job["turn_id"])
        payload = job["payload"]
        tasks = ResearchTasks(journal, job["thread_id"], record, payload["state"])
        async with asyncio.TaskGroup() as group:
            heartbeat = group.create_task(_renew_lease(journal, job["id"]))
            try:
                await execute(payload["state"], payload["call"], tasks, job=job)
            finally:
                heartbeat.cancel()
    except Exception as exc:
        log_node_failure(logger, "research_worker", exc)
    finally:
        # If execution delivered a result, this observes the finished row and leaves it intact.
        await asyncio.to_thread(abandon, journal, job["id"])
    return True


async def run(journal, *, once=False):
    from deep_research.model_config import public_model_config
    from deep_research.multi_agent_supervisor import investigate
    from deep_research.run_configuration import configuration_scope

    async def execute(state, call, tasks, *, job):
        snapshot = tasks.worker_configuration
        if snapshot and snapshot.get("configuration_version") != 1 and (
            snapshot.get("models") != public_model_config(include_catalog=False)["models"]
        ):
            raise SubmissionConflict("configuration_changed")
        from deep_research.usage_accounting import usage_scope
        identity = state.get("_usage_identity") or {}
        run_id = identity.get("run_id")
        if not run_id:
            record = tasks.journal.get(tasks.scope[0], tasks.turn_id)
            attempts = record.get("attempts", []) if record else []
            run_id = attempts[-1]["run_id"] if attempts else None
        with configuration_scope(snapshot), usage_scope(
            {**state, "effective_config": snapshot, "research_id": tasks.scope[1], "turn_id": tasks.turn_id},
            "supervisor_tools", journal=tasks.journal, thread_id=tasks.scope[0],
            run_id=run_id, managed=True, worker_job_id=job["id"],
        ):
            await investigate(state, call, tasks, job=job)

    while True:
        found = await run_one(journal, execute)
        if once:
            return
        if not found:
            await asyncio.sleep(POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Handle at most one available job and exit.")
    args = parser.parse_args()
    load_dotenv()
    journal = get_submission_journal()
    if journal is None:
        parser.error("The Atlas submission journal is unavailable.")
    asyncio.run(run(journal, once=args.once))


if __name__ == "__main__":
    main()
