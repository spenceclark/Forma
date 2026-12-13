/**
 * Static checks for an OpenUI Lang program against a component library and a set of query
 * contracts. The lang-core parser checks component names and prop shapes; it does NOT check tool
 * names, Query argument keys or field plucks (verified in Spike B). Those checks are done here on
 * the parser's own ASTs (`split` + `parseExpression`, and `ParseResult.queryStatements`).
 *
 * Anything this checker cannot resolve (an expression it does not model) is reported under
 * `unchecked`, never silently passed.
 */
import {
  createParser,
  parseExpression,
  split,
  tokenize,
  type ASTNode,
  type Library,
  type ParseResult,
} from "@openuidev/lang-core";
import type { JsonSchema, QueryContract } from "../src/runtime/bundle";

export type Severity = "error" | "warning";

export interface Diagnostic {
  severity: Severity;
  code: string;
  message: string;
  statementId?: string;
  source: "parser" | "forma";
}

export interface QueryUse {
  statementId: string;
  tool: string | null;
  args: Record<string, string>;
  refreshSeconds: number | null;
}

export interface CheckReport {
  ok: boolean;
  errors: Diagnostic[];
  warnings: Diagnostic[];
  unchecked: { statementId: string; expr: string; reason: string }[];
  queries: QueryUse[];
  state: Record<string, unknown>;
  components: string[];
  plucks: { statementId: string; expr: string; resolved: string }[];
}

// Built-ins (called as @Name) that pass an array through with the same item type.
const PASS_THROUGH = new Set(["Sort", "Filter"]);
const FIRST_ITEM = new Set(["First", "Last"]);
// react-ui's 1-D charts map any non-number value to 0 (2-D charts coerce numeric strings).
const ONE_D_CHARTS = new Set(["PieChart", "RadialChart", "SingleStackedBarChart"]);
// Steps that would need an assistant or leave the app: not allowed in model-free apps.
const FORBIDDEN_STEPS: Record<string, string> = {
  ToAssistant: "sends a message to an assistant; Forma apps run with no model",
};
const WARN_STEPS: Record<string, string> = {
  OpenUrl: "navigates away from the app",
};

const AT_BUILTINS = new Set(["Count", "First", "Last", "Sum", "Avg", "Min", "Max", "Sort", "Filter", "Round", "Abs", "Floor", "Ceil", "Each", "Run", "Set", "Reset", "ToAssistant", "OpenUrl"]);

/** Render an AST back to compact source text, for messages. */
export function exprText(node: ASTNode | null | undefined): string {
  if (!node) return "";
  switch (node.k) {
    case "Str":
      return JSON.stringify(node.v);
    case "Num":
      return String(node.v);
    case "Bool":
      return String(node.v);
    case "Null":
      return "null";
    case "Ref":
    case "Ph":
    case "StateRef":
    case "RuntimeRef":
      return node.n;
    case "Member":
      return `${exprText(node.obj)}.${node.field}`;
    case "Index":
      return `${exprText(node.obj)}[${exprText(node.index)}]`;
    case "Arr":
      return `[${node.els.map(exprText).join(", ")}]`;
    case "Obj":
      return `{${node.entries.map(([k, v]) => `${k}: ${exprText(v)}`).join(", ")}}`;
    case "Comp":
      return `${node.fn || AT_BUILTINS.has(node.name) ? "@" : ""}${node.name}(${node.args.map(exprText).join(", ")})`;
    case "BinOp":
      return `${exprText(node.left)} ${node.op} ${exprText(node.right)}`;
    case "UnaryOp":
      return `${node.op}${exprText(node.operand)}`;
    case "Ternary":
      return `${exprText(node.cond)} ? ${exprText(node.then)} : ${exprText(node.else)}`;
    case "Assign":
      return `${node.target} = ${exprText(node.value)}`;
  }
}

function describe(schema: JsonSchema): string {
  if (schema.type === "array") return `${describe(schema.items ?? {})}[]`;
  if (schema.type === "object") return `{${Object.keys(schema.properties ?? {}).join(", ")}}`;
  return schema.format ? `${schema.type ?? "?"}(${schema.format})` : (schema.type ?? "?");
}

/** Does a literal fit a contract input property? */
function literalFits(schema: JsonSchema, node: ASTNode): boolean {
  switch (node.k) {
    case "Str":
      if (node.v === "") return true; // "not ready", like null
      if (schema.type === "string") return schema.format !== "date" || /^\d{4}-\d{2}-\d{2}$/.test(node.v);
      // UI controls hold strings; the tool provider coerces integer-like strings.
      return schema.type === "integer" ? /^-?\d+$/.test(node.v) : schema.type === "number" && node.v.trim() !== "" && Number.isFinite(Number(node.v));
    case "Num":
      return schema.type === "number" || (schema.type === "integer" && Number.isInteger(node.v));
    case "Bool":
      return schema.type === "boolean";
    case "Null":
      return true; // "not ready": the tool provider waits for a value
    default:
      return true;
  }
}

type Ty = { kind: "schema"; schema: JsonSchema } | { kind: "unknown" };
const UNKNOWN: Ty = { kind: "unknown" };

export function checkProgram(source: string, library: Library, contracts: QueryContract[], allow: ReadonlySet<string> = new Set()): CheckReport {
  const errors: Diagnostic[] = [];
  const warnings: Diagnostic[] = [];
  const unchecked: CheckReport["unchecked"] = [];
  const plucks: CheckReport["plucks"] = [];
  const add = (d: Omit<Diagnostic, "source"> & { source?: Diagnostic["source"] }) => {
    const full: Diagnostic = { source: "forma", ...d };
    // Codes the caller explicitly allows (e.g. a deliberate probe) are reported as warnings.
    if (full.severity === "error" && allow.has(full.code)) full.severity = "warning";
    (full.severity === "error" ? errors : warnings).push(full);
  };

  // 1. The library's own parser: components, props, references.
  const parser = createParser(library.toJSONSchema());
  let result: ParseResult;
  try {
    result = parser.parse(source);
  } catch (e) {
    add({ severity: "error", code: "parse-exception", message: String(e), source: "parser" });
    return { ok: false, errors, warnings, unchecked, queries: [], state: {}, components: [], plucks };
  }
  for (const e of result.meta.errors) {
    add({ severity: e.severity === "warning" ? "warning" : "error", code: e.code, message: e.message, statementId: e.statementId, source: "parser" });
  }
  if (result.meta.incomplete) add({ severity: "error", code: "incomplete", message: "program is truncated (unclosed string or bracket)", source: "parser" });
  for (const name of result.meta.unresolved) add({ severity: "error", code: "unresolved", message: `"${name}" is used but never defined`, statementId: name, source: "parser" });
  for (const name of result.meta.orphaned) add({ severity: "error", code: "orphaned", message: `"${name}" is defined but not reachable from root, so it will not render`, statementId: name, source: "parser" });
  if (!result.root) add({ severity: "error", code: "no-root", message: "program renders nothing", source: "parser" });

  // 2. Our checks, on the parser's statement ASTs.
  const contractById = new Map(contracts.map((c) => [c.query_id, c]));
  const statements = new Map<string, ASTNode>();
  for (const raw of split(tokenize(source))) {
    try {
      statements.set(raw.id, parseExpression(raw.tokens));
    } catch (e) {
      add({ severity: "error", code: "parse-exception", message: `${raw.id}: ${String(e)}`, statementId: raw.id, source: "parser" });
    }
  }
  const queryStatementIds = new Map<string, QueryContract | null>();
  const queries: QueryUse[] = [];
  const queryArgStateVars = new Set<string>();
  // $variable -> the input schemas it feeds, to check values that actions @Set into it.
  const stateVarSchemas = new Map<string, JsonSchema[]>();

  for (const q of result.queryStatements) {
    const use: QueryUse = { statementId: q.statementId, tool: null, args: {}, refreshSeconds: null };
    queries.push(use);
    if (!q.toolAST || q.toolAST.k !== "Str") {
      add({ severity: "error", code: "dynamic-tool-name", message: `Query tool name must be a string literal, got ${exprText(q.toolAST)}`, statementId: q.statementId });
      queryStatementIds.set(q.statementId, null);
      continue;
    }
    use.tool = q.toolAST.v;
    const contract = contractById.get(q.toolAST.v) ?? null;
    queryStatementIds.set(q.statementId, contract);
    if (!contract) {
      add({ severity: "error", code: "unknown-tool", message: `Query tool "${q.toolAST.v}" is not one of this app's queries (${[...contractById.keys()].join(", ")})`, statementId: q.statementId });
      continue;
    }
    const props = contract.input_schema.properties ?? {};
    const required = new Set(contract.input_schema.required ?? []);
    if (q.argsAST && q.argsAST.k !== "Obj") {
      add({ severity: "error", code: "args-not-object", message: `Query arguments must be an object literal, got ${exprText(q.argsAST)}`, statementId: q.statementId });
    } else {
      const entries = q.argsAST?.entries ?? [];
      const seen = new Set<string>();
      for (const [key, value] of entries) {
        seen.add(key);
        use.args[key] = exprText(value);
        const prop = props[key];
        if (!prop) {
          add({ severity: "error", code: "unknown-argument", message: `"${contract.query_id}" has no input "${key}" (inputs: ${Object.keys(props).join(", ")})`, statementId: q.statementId });
          continue;
        }
        if (value.k === "StateRef") {
          queryArgStateVars.add(value.n);
          stateVarSchemas.set(value.n, [...(stateVarSchemas.get(value.n) ?? []), prop]);
          const initial = result.stateDeclarations[value.n];
          if (initial !== null && initial !== undefined) {
            const lit: ASTNode = typeof initial === "string" ? { k: "Str", v: initial } : typeof initial === "number" ? { k: "Num", v: initial } : typeof initial === "boolean" ? { k: "Bool", v: initial } : { k: "Null" };
            if (!literalFits(prop, lit)) add({ severity: "error", code: "argument-type", message: `${value.n} starts as ${JSON.stringify(initial)}, which does not fit "${key}": ${describe(prop)}`, statementId: q.statementId });
          }
        } else if (["Str", "Num", "Bool", "Null"].includes(value.k)) {
          if (!literalFits(prop, value)) add({ severity: "error", code: "argument-type", message: `${exprText(value)} does not fit "${key}": ${describe(prop)}`, statementId: q.statementId });
        } else {
          unchecked.push({ statementId: q.statementId, expr: `${key}: ${exprText(value)}`, reason: "argument type of a computed expression is not checked" });
        }
      }
      for (const key of required) {
        if (!seen.has(key)) add({ severity: "error", code: "missing-argument", message: `"${contract.query_id}" requires input "${key}"`, statementId: q.statementId });
      }
    }
    if (q.defaultsAST) {
      if (q.defaultsAST.k !== "Obj") {
        add({ severity: "warning", code: "defaults-shape", message: `Query default should be an object like the result, got ${exprText(q.defaultsAST)}`, statementId: q.statementId });
      } else {
        const outProps = contract.output_schema.properties ?? {};
        const keys = new Set(q.defaultsAST.entries.map(([k]) => k));
        for (const k of keys) if (!(k in outProps)) add({ severity: "error", code: "defaults-shape", message: `Query default has "${k}", which "${contract.query_id}" does not return`, statementId: q.statementId });
        for (const k of Object.keys(outProps)) if (!keys.has(k)) add({ severity: "warning", code: "defaults-shape", message: `Query default lacks "${k}"; it is undefined until the first result`, statementId: q.statementId });
      }
    } else {
      add({ severity: "warning", code: "defaults-shape", message: "Query has no default; components see null until the first result", statementId: q.statementId });
    }
    if (q.refreshAST) {
      if (q.refreshAST.k === "Num" && q.refreshAST.v > 0) use.refreshSeconds = q.refreshAST.v;
      else if (q.refreshAST.k !== "Null") add({ severity: "error", code: "refresh", message: `refresh interval must be a positive number of seconds, got ${exprText(q.refreshAST)}`, statementId: q.statementId });
    }
  }
  for (const m of result.mutationStatements) {
    add({ severity: "error", code: "mutation", message: "Mutation() is not allowed: Forma apps are read-only", statementId: m.statementId });
  }

  // 3. Walk every statement: field plucks, action steps, components used.
  const components = new Set<string>();
  const tyCache = new Map<string, Ty>();
  const inProgress = new Set<string>();
  const libraryComponents = new Set(Object.keys(library.components));
  const reported = new Set<string>();

  const statementType = (name: string): Ty => {
    const cached = tyCache.get(name);
    if (cached) return cached;
    if (queryStatementIds.has(name)) {
      const c = queryStatementIds.get(name);
      const t: Ty = c ? { kind: "schema", schema: c.output_schema } : UNKNOWN;
      tyCache.set(name, t);
      return t;
    }
    const ast = statements.get(name);
    if (!ast || inProgress.has(name)) return UNKNOWN;
    inProgress.add(name);
    const t = typeOf(ast, new Map(), name, false);
    inProgress.delete(name);
    tyCache.set(name, t);
    return t;
  };

  /** Static type of an expression, as a contract schema where it derives from a query result. */
  function typeOf(node: ASTNode, scope: Map<string, Ty>, stmt: string, report: boolean, outer = true): Ty {
    switch (node.k) {
      case "Ref":
      case "RuntimeRef":
        return scope.get(node.n) ?? statementType(node.n);
      case "Member": {
        const base = typeOf(node.obj, scope, stmt, report, false);
        if (base.kind === "unknown") {
          if (report && outer) unchecked.push({ statementId: stmt, expr: exprText(node), reason: "base is not traceable to a query result" });
          return UNKNOWN;
        }
        const expr = exprText(node);
        let s = base.schema;
        let plucked = false;
        if (s.type === "array") {
          s = s.items ?? {};
          plucked = true;
        }
        if (s.type !== "object" || !s.properties) {
          if (report) unchecked.push({ statementId: stmt, expr, reason: `".${node.field}" on ${describe(base.schema)}` });
          return UNKNOWN;
        }
        const prop = s.properties[node.field];
        if (!prop) {
          const key = `${stmt}|${expr}`;
          if (report && !reported.has(key)) {
            reported.add(key);
            add({ severity: "error", code: "unknown-field", message: `"${expr}": no field "${node.field}" in ${describe(s)}`, statementId: stmt });
          }
          return UNKNOWN;
        }
        const out: JsonSchema = plucked ? { type: "array", items: prop } : prop;
        const pluckKey = `${stmt}|${expr}|pluck`;
        if (report && outer && !reported.has(pluckKey)) {
          reported.add(pluckKey);
          plucks.push({ statementId: stmt, expr, resolved: describe(out) });
        }
        return { kind: "schema", schema: out };
      }
      case "Index": {
        const base = typeOf(node.obj, scope, stmt, report);
        return base.kind === "schema" && base.schema.type === "array" ? { kind: "schema", schema: base.schema.items ?? {} } : UNKNOWN;
      }
      case "Comp": {
        const first = node.args[0];
        if (PASS_THROUGH.has(node.name) && first) return typeOf(first, scope, stmt, false);
        if (FIRST_ITEM.has(node.name) && first) {
          const t = typeOf(first, scope, stmt, false);
          return t.kind === "schema" && t.schema.type === "array" ? { kind: "schema", schema: t.schema.items ?? {} } : UNKNOWN;
        }
        return UNKNOWN;
      }
      case "Ternary": {
        const a = typeOf(node.then, scope, stmt, false);
        return a.kind === "schema" ? a : typeOf(node.else, scope, stmt, false);
      }
      default:
        return UNKNOWN;
    }
  }

  function walk(node: ASTNode, scope: Map<string, Ty>, stmt: string): void {
    switch (node.k) {
      case "Member": {
        // Report on the outermost member of a chain; inner ones are resolved through it.
        typeOf(node, scope, stmt, true);
        let inner: ASTNode = node.obj;
        while (inner.k === "Member") inner = inner.obj;
        if (inner.k !== "Ref" && inner.k !== "RuntimeRef") walk(inner, scope, stmt);
        return;
      }
      case "Comp": {
        if (libraryComponents.has(node.name)) components.add(node.name);
        if (FORBIDDEN_STEPS[node.name]) add({ severity: "error", code: "forbidden-step", message: `@${node.name} ${FORBIDDEN_STEPS[node.name]}`, statementId: stmt });
        if (WARN_STEPS[node.name]) add({ severity: "warning", code: "step", message: `@${node.name} ${WARN_STEPS[node.name]}`, statementId: stmt });
        // A Button with no action sends its label to the assistant, which Forma apps do not have.
        const actionIndex = node.name === "Button" ? 1 : node.name === "IconButton" ? 2 : -1;
        if (actionIndex >= 0) {
          const action = node.args[actionIndex];
          if (!action || action.k === "Null") add({ severity: "error", code: "button-without-action", message: `${exprText(node)} has no action, so a click would message an assistant`, statementId: stmt });
        }
        if (ONE_D_CHARTS.has(node.name) && node.args[1]) {
          const t = typeOf(node.args[1], scope, stmt, false);
          if (t.kind === "schema" && t.schema.type === "array" && t.schema.items?.type === "string") {
            add({ severity: "error", code: "string-values-in-1d-chart", message: `${node.name} values ${exprText(node.args[1])} are strings, which ${node.name} draws as 0; wrap them in @Round(..., 2)`, statementId: stmt });
          }
        }
        // Field names passed as strings: @Sort(rows, "field", ...), @Filter(rows, "field", op, value).
        if (PASS_THROUGH.has(node.name) && node.args[0] && node.args[1]) {
          const arrTy = typeOf(node.args[0], scope, stmt, false);
          const item = arrTy.kind === "schema" && arrTy.schema.type === "array" ? arrTy.schema.items : undefined;
          const fieldArg = node.args[1];
          if (fieldArg.k !== "Str" || !item?.properties) {
            unchecked.push({ statementId: stmt, expr: exprText(node), reason: "field argument not resolvable to a contract field" });
          } else if (!(fieldArg.v in item.properties)) {
            add({ severity: "error", code: "unknown-field", message: `${exprText(node)}: no field "${fieldArg.v}" in ${describe(item)}`, statementId: stmt });
          }
        }
        // Values an action writes into a $variable that feeds a Query argument.
        if (node.name === "Set" && node.args[0]?.k === "StateRef") {
          const schemas = stateVarSchemas.get(node.args[0].n) ?? [];
          const value = node.args[1];
          if (schemas.length > 0 && value) {
            if (["Str", "Num", "Bool", "Null"].includes(value.k)) {
              for (const sch of schemas) if (!literalFits(sch, value)) add({ severity: "error", code: "argument-type", message: `${exprText(node)} sets a value that does not fit ${describe(sch)}`, statementId: stmt });
            } else {
              unchecked.push({ statementId: stmt, expr: exprText(node), reason: `value flows into a Query argument (${schemas.map(describe).join(", ")}); checked at runtime by the tool provider and the server` });
            }
          }
        }
        if (node.name === "Run") {
          const target = node.args[0];
          if (!target || (target.k !== "Ref" && target.k !== "RuntimeRef") || !queryStatementIds.has(target.n)) {
            add({ severity: "error", code: "run-target", message: `@Run needs a Query statement, got ${exprText(target)}`, statementId: stmt });
          }
        }
        if (node.name === "Each" && node.args.length >= 3) {
          const [arr, name, template] = node.args as [ASTNode, ASTNode, ASTNode];
          walk(arr, scope, stmt);
          const arrTy = typeOf(arr, scope, stmt, false);
          const itemTy: Ty = arrTy.kind === "schema" && arrTy.schema.type === "array" ? { kind: "schema", schema: arrTy.schema.items ?? {} } : UNKNOWN;
          const inner = new Map(scope);
          if (name.k === "Str") inner.set(name.v, itemTy);
          walk(template, inner, stmt);
          return;
        }
        for (const a of node.args) walk(a, scope, stmt);
        return;
      }
      case "Arr":
        for (const e of node.els) walk(e, scope, stmt);
        return;
      case "Obj":
        for (const [, v] of node.entries) walk(v, scope, stmt);
        return;
      case "BinOp":
        walk(node.left, scope, stmt);
        walk(node.right, scope, stmt);
        return;
      case "UnaryOp":
        walk(node.operand, scope, stmt);
        return;
      case "Ternary":
        walk(node.cond, scope, stmt);
        walk(node.then, scope, stmt);
        walk(node.else, scope, stmt);
        return;
      case "Index":
        walk(node.obj, scope, stmt);
        walk(node.index, scope, stmt);
        return;
      case "Assign":
        walk(node.value, scope, stmt);
        return;
      default:
        return;
    }
  }

  const stateUses = new Map<string, number>();
  for (const [name, ast] of statements) {
    if (name.startsWith("$")) continue;
    walk(ast, new Map(), name);
    const count = (n: ASTNode) => {
      if (n.k === "StateRef") stateUses.set(n.n, (stateUses.get(n.n) ?? 0) + 1);
    };
    const visit = (n: ASTNode): void => {
      count(n);
      switch (n.k) {
        case "Comp": n.args.forEach(visit); break;
        case "Arr": n.els.forEach(visit); break;
        case "Obj": n.entries.forEach(([, v]) => visit(v)); break;
        case "Member": visit(n.obj); break;
        case "Index": visit(n.obj); visit(n.index); break;
        case "BinOp": visit(n.left); visit(n.right); break;
        case "UnaryOp": visit(n.operand); break;
        case "Ternary": visit(n.cond); visit(n.then); visit(n.else); break;
        case "Assign": visit(n.value); break;
        default: break;
      }
    };
    if (!queryStatementIds.has(name)) visit(ast);
  }
  // A $variable that feeds a Query but appears in no component or action has no control.
  for (const v of queryArgStateVars) {
    if (!stateUses.get(v)) add({ severity: "warning", code: "uncontrolled-filter", message: `${v} feeds a Query but no component or action sets it` });
  }

  return {
    ok: errors.length === 0,
    errors,
    warnings,
    unchecked,
    queries,
    state: result.stateDeclarations,
    components: [...components].sort(),
    plucks,
  };
}
