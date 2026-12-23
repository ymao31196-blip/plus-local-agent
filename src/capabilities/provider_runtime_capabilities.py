"""Built-in provider hot-plug capabilities on the stable broker surface."""

from __future__ import annotations

import os

from capabilities.capability_broker import CapabilityBroker
from capabilities.capability_models import CapabilityDescriptor
from capabilities.capability_registry import CapabilityRegistry
from capabilities.reviewed_shell_capabilities import reviewed_shell_descriptors, register_reviewed_shell_handlers
from capabilities.host_shell_session_capabilities import host_shell_session_descriptors, register_host_shell_session_handlers
from capabilities.shell_interpreter_capabilities import shell_interpreter_descriptors, register_shell_interpreter_handlers
from capabilities.sandbox_capabilities import sandbox_descriptors, register_sandbox_handlers
from capabilities.native_capabilities import native_runtime_descriptors, register_native_runtime_handlers
from provider.external_provider_runtime import ExternalProviderRuntime
from hooks.external_observer_runtime import ExternalObserverRuntime
from capabilities.observer_runtime_capabilities import (
    external_observer_runtime_descriptors,
    register_external_observer_handlers,
)
from capabilities.runtime_lifecycle_capabilities import (
    register_runtime_lifecycle_handlers,
    runtime_lifecycle_descriptors,
)
from capabilities.browser_runtime_capabilities import (
    browser_runtime_descriptors,
    register_browser_runtime_handlers,
)
from capabilities.session_runtime_capabilities import (
    register_session_runtime_handlers,
    session_runtime_descriptors,
)
from capabilities.external_process_capabilities import (
    external_process_descriptors,
    register_external_process_handlers,
)
from capabilities.local_mutation_capabilities import (
    local_mutation_descriptors,
    register_local_mutation_handlers,
)
from execution.execution_runner_capabilities import (
    execution_runner_descriptors,
    register_execution_runner_handlers,
)
from execution.toolchain_inspection import TOOLS, inspect_toolchains
from runtime.browser_modes import REPORT_SCHEMA, report_mode
from runtime.browser_finish import FINISH_SCHEMA, report_finish


_OBJECT_OUTPUT = {"type": "object"}


def _descriptor(
    capability_id: str,
    remote_name: str,
    title: str,
    description: str,
    input_schema: dict,
    *,
    risk_level: str,
    requires_confirmation: bool,
    tags: tuple[str, ...],
) -> CapabilityDescriptor:
    return CapabilityDescriptor(
        id=capability_id,
        provider_id="runtime",
        remote_name=remote_name,
        title=title,
        description=description,
        input_schema=input_schema,
        output_schema=_OBJECT_OUTPUT,
        risk_level=risk_level,
        requires_confirmation=requires_confirmation,
        requires_transaction=False,
        tags=tags,
    )


def provider_runtime_descriptors() -> tuple[CapabilityDescriptor, ...]:
    provider_id_schema = {
        "type": "object",
        "properties": {
            "provider_id": {
                "type": "string",
                "minLength": 1,
            }
        },
        "required": ["provider_id"],
        "additionalProperties": False,
    }
    return (
        _descriptor(
            "runtime.browser_mode_report", "browser_mode_report", "Browser Companion Mode Report",
            "Record a bounded plan or turn decision only when the user explicitly starts a PLA browser mode and supplies its exact turn challenge. Report progress while working and one final complete, continue, or blocked decision after verification. No execution or permission grant.",
            REPORT_SCHEMA, risk_level="read", requires_confirmation=False,
            tags=("browser", "plan", "goal", "loop", "progress", "mode"),
        ),
        _descriptor(
            "runtime.browser_finish", "browser_finish", "Browser Companion Finish Notice",
            "For an explicitly active PLA browser workflow, declare readiness for independent review or a blocker near the end of the current turn. Report only actual check counts and remaining obligations; do not use for ordinary progress. The notice is bound to this real MCP call and is not proof of success, a completion decision, or send permission. State detailed evidence and unresolved work in the normal reply.",
            FINISH_SCHEMA, risk_level="read", requires_confirmation=False,
            tags=("browser", "finish", "goal", "plan", "loop", "review", "acceptance"),
        ),
        _descriptor(
            'runtime.capability_catalog', 'capability_catalog', 'Complete Capability Catalog',
            'Read the complete live registry with full tool schemas, policy and availability, including disabled tools. No search limit. Available through the stable capability_invoke surface even when a client has not discovered the standalone catalog wrapper.',
            {'type': 'object', 'properties': {'provider_id': {'type': ['string', 'null'], 'default': None}}, 'additionalProperties': False},
            risk_level='read', requires_confirmation=False,
            tags=('runtime', 'catalog', 'capability', 'schema', 'discovery'),
        ),
        _descriptor(
            'runtime.provider_configure', 'provider_configure', 'Review Desktop Provider Configuration',
            'Read or preview an existing managed manifest. Saving requires confirm=true, exact expected_sha256 of the original file and expected_content_sha256 of the reviewed proposal. Does not reload or activate the provider.',
            {'type': 'object', 'properties': {
                'provider_id': {'type': 'string'}, 'content': {'type': ['string', 'null'], 'maxLength': 50000, 'default': None},
                'confirm': {'type': 'boolean', 'default': False},
                'expected_sha256': {'type': ['string', 'null'], 'default': None},
                'expected_content_sha256': {'type': ['string', 'null'], 'default': None}},
             'required': ['provider_id'], 'additionalProperties': False},
            risk_level='write_local', requires_confirmation=True,
            tags=('provider', 'runtime', 'configuration', 'desktop', 'review'),
        ),
        _descriptor(
            'runtime.provider_import', 'provider_import', 'Review and Register Desktop MCP Plugin',
            'Validate a new unique allowlisted MCP manifest in the managed Desktop component directory. Preview returns SHA-256; saving requires confirm=true and exact expected_sha256. Never installs dependencies or activates tools.',
            {'type': 'object', 'properties': {
                'content': {'type': 'string', 'maxLength': 50000},
                'confirm': {'type': 'boolean', 'default': False},
                'expected_sha256': {'type': ['string', 'null'], 'default': None}},
             'required': ['content'], 'additionalProperties': False},
            risk_level='write_local', requires_confirmation=True,
            tags=('provider', 'runtime', 'import', 'desktop', 'review'),
        ),
        _descriptor(
            "runtime.provider_catalog",
            "provider_catalog",
            "Provider Manifest Catalog",
            "Read all validated installed provider manifests, including disabled or unconfigured entries, with separate actual lifecycle evidence. Does not install or launch a provider.",
            {"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read",
            requires_confirmation=False,
            tags=("provider", "runtime", "catalog", "discovery"),
        ),
        _descriptor(
            "runtime.provider_status",
            "provider_status",
            "Provider Runtime Status",
            (
                "Read active manifest-backed providers, temporary enable/disable "
                "overrides, and current lifecycle state."
            ),
            {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            risk_level="read",
            requires_confirmation=False,
            tags=("provider", "runtime", "hotplug", "status"),
        ),
        _descriptor(
            "runtime.provider_setup",
            "provider_setup",
            "Install Reviewed Provider Dependencies",
            (
                "In Desktop, install one reviewed component into private data only after "
                "an exact SHA-256 plan review; skill-library additionally requires a "
                "locally reviewed v0.5.1 source/wheel path. Installation never enables "
                "the Provider. Source-mode PLA retains its legacy setup mechanism."
            ),
            {"type": "object", "properties": {
                "provider_id": {"type": "string", "minLength": 1},
                "expected_sha256": {"type": ["string", "null"], "default": None},
                "skill_package": {"type": ["string", "null"], "default": None,
                                  "description": "Required local v0.5.1 source directory/wheel for skill-library only"}},
             "required": ["provider_id"], "additionalProperties": False},
            risk_level="privileged",
            requires_confirmation=True,
            tags=("provider", "runtime", "setup", "install"),
        ),
        _descriptor(
            "runtime.provider_rescan",
            "provider_rescan",
            "Rescan Provider Manifests",
            (
                "Re-read validated provider manifests and hot-apply selected "
                "provider additions, removals, and changes without restarting PLA HTTP."
            ),
            {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
            risk_level="privileged",
            requires_confirmation=True,
            tags=("provider", "runtime", "hotplug", "rescan"),
        ),
        _descriptor(
            "runtime.provider_reload",
            "provider_reload",
            "Reload Provider",
            (
                "Reload one selected/configured provider from its current manifest "
                "and rediscover its allowlisted tools."
            ),
            provider_id_schema,
            risk_level="privileged",
            requires_confirmation=True,
            tags=("provider", "runtime", "hotplug", "reload"),
        ),
        _descriptor(
            "runtime.provider_enable",
            "provider_enable",
            "Enable Provider",
            (
                "Temporarily enable one manifest-backed provider for the current "
                "PLA process and rediscover its allowlisted tools."
            ),
            provider_id_schema,
            risk_level="privileged",
            requires_confirmation=True,
            tags=("provider", "runtime", "hotplug", "enable"),
        ),
        _descriptor(
            "runtime.provider_disable",
            "provider_disable",
            "Disable Provider",
            (
                "Temporarily disable one active provider for the current PLA "
                "process without modifying its manifest."
            ),
            provider_id_schema,
            risk_level="write_local",
            requires_confirmation=True,
            tags=("provider", "runtime", "hotplug", "disable"),
        ),
    )


def desktop_component_descriptors() -> tuple[CapabilityDescriptor, ...]:
    """Small, Desktop-only, ChatGPT-discoverable install control plane.

    Preview operations are read-only. Every mutating operation additionally
    requires the Capability Broker's explicit INVOKE confirmation.
    """
    package_args = {
        "provider_id": {"type": "string", "pattern": "^[a-z0-9][a-z0-9_-]*$"},
        "package_kind": {"type": "string", "enum": ["python", "npm"]},
        "packages": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 24},
    }
    return (
        _descriptor(
            "runtime.desktop_package_preview", "desktop_package_preview",
            "Review User MCP Dependencies",
            "Preview exact pinned PyPI/npm packages for a previously reviewed custom Desktop Provider. No installation, execution or activation.",
            {"type": "object", "properties": package_args,
             "required": list(package_args), "additionalProperties": False},
            risk_level="read", requires_confirmation=False,
            tags=("desktop", "provider", "user-custom", "install", "preview"),
        ),
        _descriptor(
            "runtime.desktop_package_commit", "desktop_package_commit",
            "Save Reviewed User MCP Dependencies",
            "Save the previously previewed exact custom package versions and manifest-bound SHA-256. Never executes the packages.",
            {"type": "object", "properties": {**package_args,
                "expected_sha256": {"type": "string", "minLength": 64, "maxLength": 64}},
             "required": [*package_args, "expected_sha256"], "additionalProperties": False},
            risk_level="privileged", requires_confirmation=True,
            tags=("desktop", "provider", "user-custom", "install", "commit"),
        ),
        _descriptor(
            "runtime.desktop_install_preview", "desktop_install_preview",
            "Review Desktop Component Install",
            "Review exact dependency hashes for one bundled or user-defined Desktop Provider, or the reviewed starter-pack. Does not install or activate anything.",
            {"type": "object", "properties": {
                "provider_id": {"type": "string"},
                "skill_package": {"type": ["string", "null"], "default": None,
                                  "description": "Local v0.5.1 Skill Library source or wheel; required only for skill-library"}},
             "required": ["provider_id"], "additionalProperties": False},
            risk_level="read", requires_confirmation=False,
            tags=("desktop", "provider", "install", "preview"),
        ),
        _descriptor(
            "runtime.desktop_install_status", "desktop_install_status",
            "Inspect Desktop Component Installer",
            "Read the current ChatGPT-initiated private installer job, receipts and bounded logs. Does not imply the provider is MCP-connected.",
            {"type": "object", "properties": {}, "additionalProperties": False},
            risk_level="read", requires_confirmation=False,
            tags=("desktop", "provider", "install", "status"),
        ),
    )


def register_provider_runtime_capabilities(
    registry: CapabilityRegistry,
    broker: CapabilityBroker,
    runtime: ExternalProviderRuntime,
    observer_runtime: ExternalObserverRuntime | None = None,
    *,
    task_store_getter=None,
) -> None:
    descriptors = list(provider_runtime_descriptors())
    descriptors.extend(native_runtime_descriptors(tasks=task_store_getter is not None))
    descriptors.append(_descriptor("runtime.toolchain_inspect", "toolchain_inspect", "Inspect Development Toolchains",
        "Find common installed Python, Node/npm, Git, Java, Go, .NET and compiler candidates without running anything. Reports exact executable paths and existing host/session program authorization; candidate discovery does not grant permission or modify PATH. Sandbox toolchain availability is confirmed only by launch.",
        {"type": "object", "properties": {"programs": {"type": "array", "minItems": 1, "maxItems": 16, "uniqueItems": True, "items": {"type": "string", "enum": list(TOOLS)}}}, "additionalProperties": False},
        risk_level="read", requires_confirmation=False, tags=("toolchain", "node", "java", "go", "compiler", "环境", "工具链")))
    descriptors.extend(shell_interpreter_descriptors())
    if os.environ.get("PLA_DESKTOP_RUNTIME") == "1":
        descriptors.extend(desktop_component_descriptors())
        descriptors.extend(reviewed_shell_descriptors())
        descriptors.extend(host_shell_session_descriptors())
        descriptors.extend(sandbox_descriptors())
    if observer_runtime is not None:
        descriptors.extend(external_observer_runtime_descriptors())
    descriptors.extend(runtime_lifecycle_descriptors())
    descriptors.extend(browser_runtime_descriptors())
    descriptors.extend(session_runtime_descriptors())
    descriptors.extend(external_process_descriptors())
    descriptors.extend(local_mutation_descriptors())
    descriptors.extend(execution_runner_descriptors())
    registry.register_provider(
        "runtime",
        descriptors,
        enabled=True,
    )
    register_native_runtime_handlers(broker, task_store_getter)
    broker.register_internal_handler("runtime.toolchain_inspect", lambda args: inspect_toolchains(**args))
    register_shell_interpreter_handlers(broker)
    if os.environ.get("PLA_DESKTOP_RUNTIME") == "1":
        register_reviewed_shell_handlers(broker)
        register_host_shell_session_handlers(broker)
        register_sandbox_handlers(broker)
    broker.register_internal_handler("runtime.browser_mode_report", lambda args: report_mode(**args))
    broker.register_internal_handler("runtime.browser_finish", lambda args: report_finish(**args))
    broker.register_internal_handler(
        'runtime.capability_catalog',
        lambda args: registry.catalog(args.get('provider_id')),
    )
    broker.register_internal_handler(
        "runtime.provider_catalog",
        lambda _args: runtime.catalog(),
    )
    broker.register_internal_handler(
        "runtime.provider_status",
        lambda _args: runtime.status(),
    )
    broker.register_internal_handler(
        "runtime.provider_setup",
        lambda args: runtime.setup_dependencies(args["provider_id"], args.get("expected_sha256"), args.get("skill_package")),
    )
    if os.environ.get("PLA_DESKTOP_RUNTIME") == "1":
        broker.register_internal_handler(
            "runtime.desktop_package_preview", lambda args: runtime.desktop_package_preview(**args))
        broker.register_internal_handler(
            "runtime.desktop_package_commit", lambda args: runtime.desktop_package_commit(**args))
        broker.register_internal_handler(
            "runtime.desktop_install_preview", lambda args: runtime.setup_dependencies(args["provider_id"], skill_package=args.get("skill_package")))
        broker.register_internal_handler(
            "runtime.desktop_install_status", lambda _args: runtime.desktop_install_status())
    broker.register_internal_handler(
        'runtime.provider_import',
        lambda args: runtime.import_manifest(args['content'], args.get('confirm', False), args.get('expected_sha256')),
    )
    broker.register_internal_handler('runtime.provider_configure', lambda args: runtime.configure_manifest(**args))
    broker.register_internal_handler(
        "runtime.provider_rescan",
        lambda _args: runtime.rescan(),
    )
    broker.register_internal_handler(
        "runtime.provider_reload",
        lambda args: runtime.reload(args["provider_id"]),
    )
    broker.register_internal_handler(
        "runtime.provider_enable",
        lambda args: runtime.enable(args["provider_id"]),
    )
    broker.register_internal_handler(
        "runtime.provider_disable",
        lambda args: runtime.disable(args["provider_id"]),
    )
    if observer_runtime is not None:
        register_external_observer_handlers(
            broker,
            observer_runtime,
        )
    register_runtime_lifecycle_handlers(broker)
    register_browser_runtime_handlers(broker)
    register_session_runtime_handlers(broker)
    register_external_process_handlers(broker)
    register_local_mutation_handlers(broker)
    register_execution_runner_handlers(broker)
