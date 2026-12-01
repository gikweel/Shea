from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from shea.adapters.system import SystemClock, UuidIdGenerator
from shea.app.adapters.application_linux import LinuxApplicationAdapter
from shea.app.adapters.application_macos import MacOSApplicationAdapter
from shea.app.adapters.application_stub import ApplicationStubAdapter
from shea.app.adapters.application_windows import WindowsApplicationAdapter
from shea.app.adapters.base import Adapter
from shea.app.adapters.browser_local import LocalBrowserAdapter
from shea.app.adapters.browser_playwright import (
    PlaywrightBrowserAdapter,
    playwright_available,
)
from shea.app.adapters.network_local import LocalNetworkAdapter
from shea.app.adapters.process_local import LocalProcessAdapter
from shea.app.adapters.tool_executor import ToolExecutorAdapter
from shea.app.identity import IdentityResolver, IdentityRevalidator
from shea.app.interaction.service import InteractionService
from shea.app.recovery import ReconciliationResult
from shea.app.supervisor import ExecutionSupervisor
from shea.audit.recorder import AuditRecorder
from shea.config.resolver import ConfigResolver, build_default_resolver
from shea.contracts.models import Task
from shea.core.orchestrator import Orchestrator
from shea.credentials.broker import SheaCredentialBroker
from shea.credentials.keyring_adapter import KeyringSecureStore
from shea.credentials.ports import CredentialBroker
from shea.credentials.service import CredentialService
from shea.decision.pending import PendingConfirmationStore
from shea.decision.policy import DEFAULT_AUTHORIZATION_REQUIRED_CAPABILITIES, PolicyEngine
from shea.decision.risk import RiskEngine
from shea.decision.service import DecisionService
from shea.events.bus import EventBus
from shea.events.channels import (
    CredentialChannel,
    DecisionChannel,
    InteractionChannel,
    SecurityChannel,
    TaskChannel,
)
from shea.execution.authorization import RecordAuthorizationVerifier
from shea.execution.permit import ExecutionPermitAuthority
from shea.execution.plan_runner import PlanRunner
from shea.execution.service import ExecutionService
from shea.extensions.loader import PluginLoader
from shea.memory.broker import MemoryBroker
from shea.memory.extractor import MemoryExtractor
from shea.memory.lifecycle.expiration import MemoryLifecycleEnforcer
from shea.memory.retrieval.ranking import BoundedContextAssembler, HybridMemoryRetriever
from shea.memory.service import MemoryService
from shea.model.settings import ModelSettingsService, SwitchableModelProvider
from shea.persistence.sqlite.app_attempt_repository import SqliteAppAttemptRepository
from shea.persistence.sqlite.app_evidence_repository import SqliteAppEvidenceRepository
from shea.persistence.sqlite.app_idempotency_repository import SqliteAppIdempotencyRepository
from shea.persistence.sqlite.app_receipt_repository import SqliteAppReceiptRepository
from shea.persistence.sqlite.app_recovery_repository import SqliteAppRecoveryRepository
from shea.persistence.sqlite.app_verification_repository import SqliteAppVerificationRepository
from shea.persistence.sqlite.audit_sink import SqliteAuditSink
from shea.persistence.sqlite.authorization_repository import SqliteAuthorizationRepository
from shea.persistence.sqlite.chat_repository import SqliteChatRepository
from shea.persistence.sqlite.connection import open_connection
from shea.persistence.sqlite.decision_repository import SqliteDecisionRepository
from shea.persistence.sqlite.intent_repository import SqliteIntentRepository
from shea.persistence.sqlite.memory_repository import SqliteMemoryRepository
from shea.persistence.sqlite.migrator import run_migrations
from shea.persistence.sqlite.plan_repository import SqlitePlanRepository
from shea.persistence.sqlite.recovery_attempt_repository import SqliteRecoveryAttemptRepository
from shea.persistence.sqlite.recovery_checkpoint_repository import (
    SqliteRecoveryCheckpointRepository,
)
from shea.persistence.sqlite.request_repository import SqliteRequestRepository
from shea.persistence.sqlite.risk_repository import SqliteRiskAssessmentRepository
from shea.persistence.sqlite.session_repository import SqliteSessionRepository
from shea.persistence.sqlite.task_repository import SqliteTaskRepository
from shea.persistence.sqlite.tool_execution_repository import SqliteToolExecutionRepository
from shea.persistence.sqlite.unit_of_work import SqliteUnitOfWork
from shea.persistence.sqlite.vault_repository import SqliteVaultRepository
from shea.persistence.sqlite.verification_repository import SqliteVerificationRepository
from shea.persistence.vector.fts_adapter import FtsVectorStore
from shea.planning.service import PlanningService
from shea.planning.templates import PlanTemplateRegistry
from shea.ports.execution_boundary import ExecutionBoundary
from shea.ports.model_provider import ModelProvider
from shea.profiles.service import ProfileService
from shea.recovery.checkpoint import RecoveryCheckpointService
from shea.recovery.service import RecoveryService
from shea.security.filesystem_policy import FilesystemPolicy
from shea.security.gate import SecurityGate
from shea.security.injection import PromptInjectionDetector
from shea.security.network_policy import NetworkPolicy
from shea.security.sandbox import SandboxedExecutionBoundary
from shea.security.service import SecurityService
from shea.tools.builtin.register import register_builtin_tools
from shea.tools.executor import ToolExecutor
from shea.tools.registry import ToolRegistry
from shea.understanding.deterministic import DeterministicIntentMatcher
from shea.verification.service import VerificationService
from shea.verification.verifier import VerifierRegistry

DemoIntentRegistrar = Callable[..., None]
try:
    from shea.bootstrap_demo import register_demo_intent as _register_demo_intent

    register_demo_intent: DemoIntentRegistrar | None = _register_demo_intent
except ImportError:
    register_demo_intent = None


@dataclass
class SheaRuntime:
    """Process-wide wired graph. Construct once at startup."""

    conn: sqlite3.Connection
    chat_repository: SqliteChatRepository
    session_repository: SqliteSessionRepository
    request_repository: SqliteRequestRepository
    intent_repository: SqliteIntentRepository
    plan_repository: SqlitePlanRepository
    interaction_service: InteractionService
    unit_of_work: SqliteUnitOfWork
    orchestrator: Orchestrator
    tool_registry: ToolRegistry
    execution_supervisor: ExecutionSupervisor
    execution_service: ExecutionService
    planning_service: PlanningService
    plan_runner: PlanRunner
    recovery_service: RecoveryService
    recovery_checkpoint_service: RecoveryCheckpointService
    decision_service: DecisionService
    pending_confirmations: PendingConfirmationStore
    verification_service: VerificationService
    security_service: SecurityService
    event_bus: EventBus
    memory_service: MemoryService
    profile_service: ProfileService
    credential_broker: CredentialBroker
    credential_service: CredentialService
    model_provider: SwitchableModelProvider
    model_settings_service: ModelSettingsService
    memory_extractor: MemoryExtractor
    config_resolver: ConfigResolver
    filesystem_policy: FilesystemPolicy

    def reconcile_app_plane(self) -> list[ReconciliationResult]:
        return self.recovery_service.reconcile_app_plane()

    def reconcile_stranded_tasks(self) -> list[Task]:
        return self.recovery_service.reconcile_stranded_tasks()


def _load_dotenv() -> None:
    """Load an explicit or local .env file, using only the standard library.

    Vars already set in the environment are NOT overwritten — explicit exports
    always win. This means ``SHEA_MODEL_PROVIDER=ghost python -m shea`` still
    works as expected.
    """
    explicit_path = os.environ.get("SHEA_ENV_FILE")
    candidates = (
        [Path(explicit_path).expanduser()]
        if explicit_path
        else [
            Path(__file__).parent.parent.parent / ".env",
            Path.cwd() / ".env",
        ]
    )
    for dotenv_path in candidates:
        if not dotenv_path.is_file():
            continue
        with open(dotenv_path) as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip().strip("\"'")   # strip optional quotes
                if key and key not in os.environ:    # don't override existing vars
                    os.environ[key] = value
        break


def _logical_root(value: str) -> str:
    """Absolute, normalized, *logical* form of a root. `FilesystemPolicy`
    matches by pure path-string logic (no symlink resolution), so roots are
    normalized the same way here; a relative root could never match an
    absolute request path and would silently deny everything."""
    return os.path.normpath(os.path.abspath(os.path.expanduser(value)))


def _resolve_filesystem_roots(
    explicit: Iterable[str] | None,
    resolver: ConfigResolver,
    workspace: Path,
) -> frozenset[str]:
    """Which directories the filesystem policy lets Shea touch.

    Precedence, most authoritative first:
      1. the caller's explicit `filesystem_roots=` (code decided). An
         explicitly empty collection means "no filesystem access" and is
         honoured as such — never widened to the workspace.
      2. `SHEA_FILESYSTEM_ROOTS` from the effective configuration
         (pathsep-separated string, or a list from a config file).
      3. the workspace alone — the narrowest useful default. (Not the
         process cwd: an unset variable must never widen scope.)
    """
    if explicit is not None:
        return frozenset(_logical_root(str(item)) for item in explicit if str(item).strip())

    configured = resolver.resolve("SHEA_FILESYSTEM_ROOTS", None)
    if isinstance(configured, str):
        candidates: list[str] = configured.split(os.pathsep)
    elif isinstance(configured, list | tuple):
        candidates = []
        configured_items = cast(list[object] | tuple[object, ...], configured)
        for item in configured_items:
            if isinstance(item, str):
                candidates.append(item)
    else:
        candidates = []

    roots = frozenset(_logical_root(item) for item in candidates if item.strip())
    if roots:
        return roots
    if configured not in (None, "", [], ()):
        logging.getLogger(__name__).warning(
            "SHEA_FILESYSTEM_ROOTS=%s contained no usable paths; using the workspace only.",
            repr(cast(object, configured)),
        )
    return frozenset({str(workspace)})


def build_runtime(
    db_path: Path | str = ":memory:",
    *,
    workspace: Path | str = "./workspace",
    register_builtins: bool = True,
    filesystem_roots: Iterable[str] | None = None,
    execution_boundary: ExecutionBoundary | None = None,
    config_resolver: ConfigResolver | None = None,
    allow_unsafe_execution: bool = False,
    include_http_fetch: bool = False,
    model_provider: ModelProvider | None = None,
    register_demo_intents: bool = True,
    include_ep_network: bool = False,
    include_ep_application: bool = False,
    include_ep_process: bool = False,
    include_audio: bool = False,
) -> SheaRuntime:
    """Build the V1 runtime and reconcile unfinished app-plane work.

    ``execution_boundary`` defaults to ``SandboxedExecutionBoundary()``, so a
    boundary is always present. ``allow_unsafe_execution`` is therefore
    accepted but currently has no effect here: ``ToolExecutor`` only looks at
    it when it is constructed with *no* boundary, which this function never
    does. To change isolation, pass ``execution_boundary``.
    """
    from shea.observability.tracer import configure_tracing
    configure_tracing()
    # Auto-load .env from the project root so credentials don't need manual export
    _load_dotenv()
    conn = open_connection(db_path)
    run_migrations(conn)
    unit_of_work = SqliteUnitOfWork(conn)
    chat_repository = SqliteChatRepository(conn, unit_of_work=unit_of_work)
    clock = SystemClock()
    id_generator = UuidIdGenerator()

    event_bus = EventBus()
    task_channel = TaskChannel(event_bus, clock, id_generator)

    task_repository = SqliteTaskRepository(conn, unit_of_work=unit_of_work)
    recovery_checkpoint_repository = SqliteRecoveryCheckpointRepository(
        conn,
        unit_of_work=unit_of_work,
    )
    recovery_checkpoint_service = RecoveryCheckpointService(
        task_repository=task_repository,
        checkpoint_repository=recovery_checkpoint_repository,
    )
    plan_repository = SqlitePlanRepository(conn, unit_of_work=unit_of_work)
    receipt_repository = SqliteAppReceiptRepository(conn, unit_of_work=unit_of_work)
    audit_sink = SqliteAuditSink(conn, unit_of_work=unit_of_work)
    audit = AuditRecorder(sink=audit_sink, clock=clock, id_generator=id_generator)
    orchestrator = Orchestrator(
        task_repository=task_repository,
        audit=audit,
        clock=clock,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
        task_channel=task_channel,
        receipt_acceptance_verifier=lambda task_id, receipt_id: (
            (receipt := receipt_repository.get(receipt_id)) is not None
            and receipt.state.value == "ATTEMPTING"
            and receipt.metadata.get("task_id") == task_id
        ),
    )
    if model_provider is not None:
        provider = model_provider
    else:
        from shea.provider.factory import build_provider_routing_service
        provider = build_provider_routing_service(audit=audit)

    decision_repository = SqliteDecisionRepository(conn, unit_of_work=unit_of_work)
    vault_repo = SqliteVaultRepository(conn, unit_of_work=unit_of_work)
    secure_store = KeyringSecureStore(service_name="shea_agent")
    switchable_provider = SwitchableModelProvider(provider)
    model_settings_service = ModelSettingsService(
        secure_store=secure_store,
        provider=switchable_provider,
    )
    provider = switchable_provider
    credential_broker = SheaCredentialBroker(vault=vault_repo, secure_store=secure_store)
    credential_channel = CredentialChannel(event_bus, clock, id_generator)
    credential_service = CredentialService(
        vault=vault_repo,
        secure_store=secure_store,
        ids=id_generator,
        clock=clock,
        channel=credential_channel,
    )
    risk_repository = SqliteRiskAssessmentRepository(conn, unit_of_work=unit_of_work)
    authorization_repository = SqliteAuthorizationRepository(conn, unit_of_work=unit_of_work)
    intent_repository = SqliteIntentRepository(conn, unit_of_work=unit_of_work)
    session_repository = SqliteSessionRepository(conn, unit_of_work=unit_of_work, clock=clock)
    request_repository = SqliteRequestRepository(conn, unit_of_work=unit_of_work)
    tool_execution_repository = SqliteToolExecutionRepository(
        conn, unit_of_work=unit_of_work
    )
    verification_repository = SqliteVerificationRepository(conn, unit_of_work=unit_of_work)
    recovery_attempt_repository = SqliteRecoveryAttemptRepository(
        conn, unit_of_work=unit_of_work
    )

    registry = ToolRegistry()
    workspace = Path(workspace).resolve() if not isinstance(workspace, Path) else workspace
    workspace.mkdir(parents=True, exist_ok=True)
    matcher = DeterministicIntentMatcher()
    templates = PlanTemplateRegistry()
    network_policy = NetworkPolicy()
    # Effective configuration is built here, in the composition root, and
    # injected — subsystems never read config files or the environment
    # themselves. Pass an explicit `ConfigResolver()` to opt out (tests).
    resolver = config_resolver if config_resolver is not None else build_default_resolver()
    filesystem_policy = FilesystemPolicy(
        allowed_roots=_resolve_filesystem_roots(filesystem_roots, resolver, workspace)
    )
    verifier_registry = VerifierRegistry()
    if register_builtins:
        register_builtin_tools(
            registry,
            filesystem_policy=filesystem_policy,
            network_policy=network_policy,
            verifier_registry=verifier_registry,
            include_http_fetch=include_http_fetch,
            include_audio=include_audio,
        )
    if register_demo_intents and register_demo_intent is not None:
        register_demo_intent(matcher, templates, workspace=workspace)
    permit_authority = ExecutionPermitAuthority()
    execution_boundary = execution_boundary or SandboxedExecutionBoundary()
    tool_executor = ToolExecutor(
        registry,
        boundary=execution_boundary,
        allow_unsafe_execution=allow_unsafe_execution,
        permit_authority=permit_authority,
        require_permit=True,
    )
    adapters: list[Adapter] = []
    if include_ep_process:
        adapters.append(LocalProcessAdapter())
    if include_ep_application:
        adapters.extend(
            [
                LinuxApplicationAdapter(),
                MacOSApplicationAdapter(),
                WindowsApplicationAdapter(),
                ApplicationStubAdapter(),
            ]
        )
    if include_ep_network:
        adapters.append(
            LocalNetworkAdapter(
                policy=network_policy,
                credential_broker=credential_broker,
            )
        )
        adapters.append(LocalBrowserAdapter())
        if playwright_available():
            adapters.append(PlaywrightBrowserAdapter())
    adapters.append(
        ToolExecutorAdapter(
            tool_executor,
            permit_authority=permit_authority,
            credential_broker=credential_broker,
        )
    )

    attempt_repository = SqliteAppAttemptRepository(conn, unit_of_work=unit_of_work)
    evidence_repository = SqliteAppEvidenceRepository(conn, unit_of_work=unit_of_work)
    app_verification_repository = SqliteAppVerificationRepository(
        conn, unit_of_work=unit_of_work
    )
    idempotency_repository = SqliteAppIdempotencyRepository(
        conn, unit_of_work=unit_of_work
    )
    app_recovery_repository = SqliteAppRecoveryRepository(
        conn, unit_of_work=unit_of_work
    )
    supervisor = ExecutionSupervisor(
        adapters=adapters,
        receipt_repository=receipt_repository,
        attempt_repository=attempt_repository,
        evidence_repository=evidence_repository,
        verification_repository=app_verification_repository,
        idempotency_repository=idempotency_repository,
        recovery_repository=app_recovery_repository,
        identity_resolver=IdentityResolver(),
        identity_revalidator=IdentityRevalidator(),
        clock=clock,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
        authorization_verifier=RecordAuthorizationVerifier(
            authorizations=authorization_repository,
            tasks=task_repository,
            plans=plan_repository,
            clock=clock,
        ),
    )

    decision_channel = DecisionChannel(event_bus, clock, id_generator)
    pending_confirmations = PendingConfirmationStore()
    # One policy/risk instance shared by the task path (DecisionService) and
    # the conversational path (InteractionService), so they can never drift.
    # `memory.write` needs authorization: Shea remembering things is a real
    # side effect even when no Task exists.
    policy_engine = PolicyEngine(
        authorization_required_capabilities=DEFAULT_AUTHORIZATION_REQUIRED_CAPABILITIES
        | {"memory.write"}
    )
    risk_engine = RiskEngine()
    decision_service = DecisionService(
        policy_engine=policy_engine,
        risk_engine=risk_engine,
        orchestrator=orchestrator,
        decision_repository=decision_repository,
        pending_confirmations=pending_confirmations,
        risk_repository=risk_repository,
        authorization_repository=authorization_repository,
        plan_repository=plan_repository,
        audit=audit,
        clock=clock,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
        channel=decision_channel,
    )
    security_channel = SecurityChannel(event_bus, clock, id_generator)
    security_service = SecurityService(
        gate=SecurityGate(
            network_policy=network_policy,
            filesystem_policy=filesystem_policy,
        ),
        injection_detector=PromptInjectionDetector(),
        orchestrator=orchestrator,
        audit=audit,
        unit_of_work=unit_of_work,
        security_channel=security_channel,
    )
    from shea.events.channels import ExecutionChannel
    execution_channel = ExecutionChannel(event_bus, clock, id_generator)
    execution_service = ExecutionService(
        execution_channel=execution_channel,
        permit_authority=permit_authority,
        tool_executor=tool_executor,
        execution_supervisor=supervisor,
        orchestrator=orchestrator,
        decision_repository=decision_repository,
        authorization_repository=authorization_repository,
        plan_repository=plan_repository,
        tool_execution_repository=tool_execution_repository,
        audit=audit,
        id_generator=id_generator,
        security_service=security_service,
        unit_of_work=unit_of_work,
        clock=clock,
        credential_broker=credential_broker,
    )
    verification_service = VerificationService(
        verifier_registry=verifier_registry,
        orchestrator=orchestrator,
        tool_execution_repository=tool_execution_repository,
        verification_repository=verification_repository,
        audit=audit,
        clock=clock,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
    )
    memory_store = SqliteMemoryRepository(conn, unit_of_work=unit_of_work)
    vector_store = FtsVectorStore(conn, unit_of_work=unit_of_work)
    memory_retriever = HybridMemoryRetriever(vector_store, memory_store)
    context_assembler = BoundedContextAssembler(clock, retriever=memory_retriever)
    memory_lifecycle = MemoryLifecycleEnforcer(conn, clock, unit_of_work=unit_of_work)
    profile_service = ProfileService(conn, unit_of_work=unit_of_work)
    memory_service = MemoryService(
        memory_store=memory_store,
        vector_store=vector_store,
        retriever=memory_retriever,
        assembler=context_assembler,
        lifecycle=memory_lifecycle,
    )
    memory_broker = MemoryBroker(
        memory_service=memory_service,
        clock=clock,
        id_generator=id_generator,
        model_provider=provider,
    )

    planning_service = PlanningService(
        orchestrator=orchestrator,
        deterministic_matcher=matcher,
        template_registry=templates,
        tool_registry=registry,
        intent_repository=intent_repository,
        plan_repository=plan_repository,
        session_repository=session_repository,
        request_repository=request_repository,
        audit=audit,
        clock=clock,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
        model_provider=provider,
        memory_service=memory_service,
        context_assembler=context_assembler,
    )
    recovery_service = RecoveryService(
        orchestrator=orchestrator,
        recovery_attempt_repository=recovery_attempt_repository,
        tool_execution_repository=tool_execution_repository,
        verification_repository=verification_repository,
        audit=audit,
        id_generator=id_generator,
        unit_of_work=unit_of_work,
        execution_supervisor=supervisor,
        decision_repository=decision_repository,
        authorization_repository=authorization_repository,
        clock=clock,
    )
    plan_runner = PlanRunner(
        decision_service=decision_service,
        execution_service=execution_service,
        verification_service=verification_service,
        security_service=security_service,
        plan_repository=plan_repository,
        tool_registry=registry,
        pending_confirmations=pending_confirmations,
        clock=clock,
    )

    memory_extractor = MemoryExtractor(
        event_bus=event_bus,
        memory_broker=memory_broker,
        intent_repository=intent_repository,
        request_repository=request_repository,
        tool_execution_repository=tool_execution_repository,
        model_provider=provider,
    )

    interaction_service = InteractionService(
        planning_service=planning_service,
        plan_runner=plan_runner,
        orchestrator=orchestrator,
        request_repository=request_repository,
        interaction_channel=InteractionChannel(event_bus, clock, id_generator),
        policy_engine=policy_engine,
        risk_engine=risk_engine,
        audit=audit,
    )

    runtime = SheaRuntime(
        conn=conn,
        chat_repository=chat_repository,
        session_repository=session_repository,
        request_repository=request_repository,
        intent_repository=intent_repository,
        plan_repository=plan_repository,
        unit_of_work=unit_of_work,
        orchestrator=orchestrator,
        tool_registry=registry,
        execution_supervisor=supervisor,
        execution_service=execution_service,
        planning_service=planning_service,
        interaction_service=interaction_service,
        plan_runner=plan_runner,
        recovery_service=recovery_service,
        recovery_checkpoint_service=recovery_checkpoint_service,
        decision_service=decision_service,
        pending_confirmations=pending_confirmations,
        verification_service=verification_service,
        security_service=security_service,
        event_bus=event_bus,
        memory_service=memory_service,
        profile_service=profile_service,
        credential_broker=credential_broker,
        credential_service=credential_service,
        model_provider=switchable_provider,
        model_settings_service=model_settings_service,
        memory_extractor=memory_extractor,
        config_resolver=resolver,
        filesystem_policy=filesystem_policy,
    )
    runtime.reconcile_app_plane()
    runtime.reconcile_stranded_tasks()

    # Load dynamic extensions/plugins
    plugin_loader = PluginLoader(plugin_dir=f"{workspace}/plugins")
    plugin_loader.load_plugins(runtime)
    return runtime

if __name__ == "__main__":
    import os
    print("Initializing SHEA Runtime and migrating database...")
    db_path = os.environ.get("SHEA_DB_PATH", "shea.db")
    workspace = os.environ.get("SHEA_WORKSPACE", "./workspace")
    runtime = build_runtime(db_path=db_path, workspace=workspace)
    print(f"Success. Database created at {db_path}")
