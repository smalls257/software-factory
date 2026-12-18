export type NodeType = 'agent' | 'action' | 'evaluator' | 'gate';
export type GatePolicy = 'fail_open' | 'fail_closed' | 'route_to_human';
export type FieldType = 'string' | 'number' | 'boolean' | 'array' | 'object';
export type McpTransport = 'stdio' | 'sse' | 'streamable_http';

export interface CatalogNode {
  id: string;
  name: string;
  version: number;
  description: string;
  tags: string[];
  author: string;
  node_type: NodeType;
  function_ref: string;
  reads: string[];
  writes: string[];
  operation_summary: string;
  source_code?: string | null;
  gate_policy: GatePolicy | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface StateFieldDef {
  id: string;
  name: string;
  field_type: FieldType;
  description: string;
  constraints: Record<string, unknown>;
  default_value: unknown;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface McpServer {
  id: string;
  name: string;
  description: string;
  transport: McpTransport;
  command: string | null;
  args: string[];
  env_vars: Record<string, string>;
  url: string | null;
  headers: Record<string, string>;
  is_system: boolean;
  default_permissions: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ToolDef {
  id: string;
  name: string;
  description: string;
  server_id: string;
  input_schema: Record<string, unknown> | null;
  permission_schema: Record<string, unknown>;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface DiscoveryResult {
  created: string[];
  updated: string[];
  removed: string[];
}
