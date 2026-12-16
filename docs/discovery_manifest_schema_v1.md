# Discovery Manifest Schema v1

Discovery Manifests define how registered MCP capabilities are grouped into logical components for search and expansion. They replace the hard-coded GROUPS table in capabilities.component_index.

A Discovery Manifest is advisory metadata. It does not register tools, define input schemas, authorize invocation, change risk levels, or bypass Provider availability and broker policy.

## File layout

The development source stores one JSON file per Provider:

- discovery_manifests/<provider_id>.json

The Desktop build copies the reviewed files to:

- provider-assets/discovery_manifests/

The Desktop Runtime reads the packaged directory through PLA_DISCOVERY_MANIFEST_DIR. Source/headless runs default to the repository's discovery_manifests/ directory.

A Provider does not need a Discovery Manifest to become discoverable. When no valid manifest exists, PLA creates a generated <provider_id>.other component from the registered capability titles, descriptions and tags.

## Schema

    {
      "schema_version": 1,
      "manifest_version": 1,
      "provider_id": "example",
      "components": [
        {
          "id": "documents",
          "title": "Example documents",
          "description": "Read and edit example documents.",
          "aliases": ["document", "report", "文档"],
          "capability_prefixes": ["read_document_", "write_document_"],
          "use_cases": ["Read reports", "Edit document content"],
          "examples": ["Read a report and extract its sections"],
          "tags": ["document", "report"],
          "default": false
        },
        {
          "id": "other",
          "title": "Other example capabilities",
          "description": "Remaining capabilities from this Provider.",
          "aliases": ["example"],
          "capability_prefixes": [],
          "use_cases": [],
          "examples": [],
          "tags": [],
          "default": true
        }
      ]
    }

### Top-level fields

| Field | Required | Meaning |
|---|---|---|
| schema_version | yes | Manifest format version. Currently 1. |
| manifest_version | yes | Provider-authored revision, positive integer. |
| provider_id | yes | Must match the Provider ID and filename stem. |
| components | yes | Ordered list of logical component definitions. |

### Component fields

| Field | Required | Meaning |
|---|---|---|
| id | yes | Component suffix. Full ID is <provider_id>.<id>. |
| title | yes | Short display name. |
| description | yes | Concise explanation of the component's scope. |
| aliases | no | Exact phrases and terms used for discovery. |
| capability_prefixes | no | Capability remote-name prefixes assigned to this component. |
| use_cases | no | Typical tasks this component supports. |
| examples | no | Natural-language example requests. |
| tags | no | Domain and task keywords. |
| default | no | Assigns unmatched Provider capabilities to this component. |

Array fields default to empty arrays. A component must define at least one capability_prefixes entry or set default to true. A Provider may define at most one default component.

## Capability assignment

For each registered capability, PLA:

1. Finds the manifest for its physical provider_id.
2. Checks component capability_prefixes against the capability's remote-name suffix.
3. Uses the first matching component in manifest array order.
4. If no prefix matches, assigns the capability to the Provider's default: true component, if present.
5. Otherwise assigns it to an automatically generated <provider_id>.other component.

Manifest array order is therefore significant when prefixes overlap. More specific prefixes should appear before broad prefixes. Exact duplicate prefixes within one Provider manifest are rejected.

A manifest can cover only part of a Provider. Unmatched capabilities remain available in the generated .other component rather than disappearing.

## Validation and failure behavior

The loader rejects unknown fields, invalid identifiers, unsupported schema versions, duplicate component IDs, duplicate exact prefixes, multiple defaults, oversized files, invalid array values and symlinked files.

An invalid optional Discovery Manifest is ignored and recorded as a discovery-manifest diagnostic. It does not prevent the Provider from registering or executing its own capabilities. Its capabilities remain discoverable through the generated .other fallback.

The loader reads only JSON metadata. It never imports code or interprets manifest text as executable instructions.

## Search document

For every populated component, PLA builds a normalized, field-separated search document from:

- Provider ID and Provider label
- Component title and description
- Aliases
- Use cases and examples
- Component tags
- Registered capability titles, descriptions and tags

Field weights are defined centrally in capabilities.component_index.SEARCH_FIELD_WEIGHTS. Current retrieval uses field-weighted BM25 over the normalized document, with exact alias matches contributing a secondary boost. The candidate threshold, BM25 k1/b parameters and field weights are centralized in capabilities.component_index. The search result exposes the matched fields and retrieval method for inspection.

## Security and compatibility

- Physical Provider IDs and capability IDs remain unchanged.
- Component search and expansion remain read-only.
- Component expansion continues to omit full input/output schemas.
- Provider availability and registry revision checks remain authoritative.
- Manifest metadata never changes risk level, confirmation, transaction, path, credential or invocation policy.
- No MCP top-level tool name or schema changes are introduced by this migration.

## Adding a Provider

A third-party Provider can be installed without adding a Discovery Manifest. PLA automatically creates a generated component from the capability catalog.

If a curated grouping is needed, add <provider_id>.json following this schema. Keep the file declarative and scoped to that Provider. Restart the Runtime after changing packaged manifests; the current source implementation also detects file changes during discovery refresh.
