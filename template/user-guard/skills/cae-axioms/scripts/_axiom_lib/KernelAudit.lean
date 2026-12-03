-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  KernelAudit.lean
  零 Mathlib / 零 Lake 受控单文件真内核 Lean 4 审计驱动（fail-closed）：
  1. `header <lean_file>` / `header-batch <files...>`：调用 Lean.Parser.parseHeader + Elab.headerToImports 提取 AST 级真实导入与解析诊断。
  2. `audit <module_name> <lean_file>` / `audit-batch <Mod File>...`：
     - 解析真实文件头部导入；
     - 在不调用 enableInitializersExecution 且 loadExts := false 的前提下加载洁净现编 .olean（隔离 initialize 进程劫持）；
     - 对目标模块全部常量执行 Lean.Kernel.Environment.replay 内核重放（防御篡改 .olean / skipKernelTC）；
     - 遍历 moduleData.constNames 与模块序列化扩展，全量拦截 axiomInfo / opaqueInfo / isUnsafe / implemented_by / extern / csimp / initFn；
     - 对全部常量运行 Lean.collectAxioms 并要求公理闭包属于 {propext, Classical.choice, Quot.sound}；
     - 在内核 Expr 层精确校验公开与私有用户归纳类型（inductInfo）构造子非空与 _root_.Nonempty 零前提见证，以及公开 thmInfo 无 False 前件与 True 退化结论；
     - 驱动自身按上述全部条件执行 fail-closed 判定：任一违例即置 ok=false 并返回非零退出码 2（黄金签名比对与跨模块白名单策略由外层 lean_gate.py 补充核验）。
-/

import Lean

set_option autoImplicit false

open Lean

private def jsonEscape (s : String) : String :=
  s.foldl (init := "") fun acc c =>
    match c with
    | '"'  => acc ++ "\\\""
    | '\\' => acc ++ "\\\\"
    | '\n' => acc ++ "\\n"
    | '\r' => acc ++ "\\r"
    | '\t' => acc ++ "\\t"
    | _    =>
      if c.toNat < 16 then
        acc ++ "\\u000" ++ String.ofList (Nat.toDigits 16 c.toNat)
      else if c.toNat < 32 then
        acc ++ "\\u00" ++ String.ofList (Nat.toDigits 16 c.toNat)
      else
        acc.push c

private def jsonStr (s : String) : String :=
  "\"" ++ jsonEscape s ++ "\""

private def jsonBool (b : Bool) : String :=
  if b then "true" else "false"

private def jsonStrArray (xs : Array String) : String :=
  "[" ++ String.intercalate "," (xs.toList.map jsonStr) ++ "]"

private def dedupStrings (xs : Array String) : Array String :=
  xs.foldl (init := #[]) fun acc s =>
    if acc.contains s then acc else acc.push s

private def parseHeaderReport (filePath : String) : IO (Array String × Array String) := do
  let src ← IO.FS.readFile filePath
  let ictx := Parser.mkInputContext src filePath
  let (header, _pstate, msgs) ← Parser.parseHeader ictx
  let imports := dedupStrings ((Elab.headerToImports header).map (fun imp => imp.module.toString))
  let mut errs : Array String := #[]
  for msg in msgs.toList do
    if msg.severity == MessageSeverity.error then
      let s ← msg.toString
      errs := errs.push s.trimAscii.toString
  return (imports, errs)

private def isAllowedAuxUnsafe (env : Environment) (cname : Name) : Bool :=
  match cname with
  | .str parent "_unsafe_rec" =>
    match env.find? parent with
    | some (.inductInfo ind) => !ind.isUnsafe
    | _ => false
  | .str (.str parent "ctorIdx") "_impl" =>
    match env.find? parent with
    | some (.inductInfo ind) =>
      !ind.isUnsafe && Compiler.getImplementedBy? env (.str parent "ctorIdx") == some cname
    | _ => false
  | _ => false

private def isAllowedAuxImplementedBy (env : Environment) (cname : Name) : Bool :=
  match cname with
  | .str parent "ctorIdx" =>
    match env.find? parent with
    | some (.inductInfo ind) =>
      !ind.isUnsafe && Compiler.getImplementedBy? env cname == some (.str cname "_impl")
    | _ => false
  | _ => false

private def isForbiddenNonemptyWrapper (n : Name) : Bool :=
  n == ``Or || n == ``Sum || n == ``Option || n == ``List || n == ``Not || n == ``PUnit || n == ``Unit

private def extractStrictNonemptyTarget (e : Expr) : Option String :=
  if e.isForall then
    none
  else
    let fn := e.getAppFn
    let args := e.getAppArgs
    if fn.constName? == some ``Nonempty && args.size == 1 then
      let inner := args[0]!
      if inner.isForall then
        none
      else
        match inner.getAppFn.constName? with
        | some targetName =>
          if isForbiddenNonemptyWrapper targetName then none
          else some targetName.toString
        | none => none
    else
      none

private def isTrivialTrueExpr : Nat → Expr → Bool
  | 0, _ => false
  | fuel + 1, e =>
    let fn := e.getAppFn
    let args := e.getAppArgs
    if fn.constName? == some ``True || fn.constName? == some ``PUnit || fn.constName? == some ``Unit then
      true
    else if (fn.constName? == some ``id || fn.constName? == some ``Id) && args.size >= 2 then
      isTrivialTrueExpr fuel args[args.size - 1]!
    else
      false

private def isDefinitelyFalseExpr : Nat → Expr → Bool
  | 0, _ => false
  | fuel + 1, .forallE _ dom body _ =>
    isTrivialTrueExpr fuel dom && isDefinitelyFalseExpr fuel body
  | fuel + 1, e =>
    let fn := e.getAppFn
    let args := e.getAppArgs
    if fn.constName? == some ``False || fn.constName? == some ``Empty || fn.constName? == some ``PEmpty then
      true
    else if fn.constName? == some ``Not && args.size == 1 then
      isTrivialTrueExpr fuel args[0]!
    else if (fn.constName? == some ``id || fn.constName? == some ``Id) && args.size >= 2 then
      isDefinitelyFalseExpr fuel args[args.size - 1]!
    else
      false

private def hasFalseHypothesis (e : Expr) : Bool :=
  match e with
  | .forallE _ dom body _ =>
    if isDefinitelyFalseExpr 32 dom then true
    else hasFalseHypothesis body
  | _ => false

private def isTrivialTrueConclusion (e : Expr) : Bool :=
  match e with
  | .forallE _ _ body _ => isTrivialTrueConclusion body
  | _ => isTrivialTrueExpr 32 e

private def isCompilerAuxConst (env : Environment) (cname : Name) : Bool :=
  if isPrivateName cname then
    true
  else if env.isProjectionFn cname || isAuxRecursor env cname || isNoConfusion env cname then
    true
  else
    match cname with
    | .str parent leaf =>
      let isParentInd := match env.find? parent with | some (.inductInfo _) => true | _ => false
      let isStdAuxLeaf :=
        leaf.startsWith "_proof_"
        || leaf.startsWith "match_"
        || leaf.startsWith "_eq_"
        || leaf.startsWith "eq_"
        || leaf.startsWith "_sunfold"
        || leaf.startsWith "_cstage"
        || leaf.startsWith "_closed_"
        || leaf.startsWith "_sparseCasesOn"
        || leaf == "_unsafe_rec" || leaf == "_impl" || leaf == "_rarg" || leaf == "_boxed"
        || leaf == "rec" || leaf == "recOn" || leaf == "casesOn" || leaf == "brecOn"
        || leaf == "below" || leaf == "ibelow" || leaf == "binductionOn"
        || leaf == "noConfusion" || leaf == "noConfusionType" || leaf == "ctorIdx"
        || leaf == "ctorElim" || leaf == "ctorElimType" || leaf == "toCtorIdx"
        || leaf == "sizeOf_spec" || leaf == "inj" || leaf == "injEq" || leaf == "elim"
        || leaf == "ndrec" || leaf == "ndrecOn" || leaf == "drec"
      if isStdAuxLeaf then
        true
      else if isParentInd && (leaf == "mk" || leaf.startsWith "mk.") then
        true
      else
        match parent with
        | .str gp pleaf =>
          let isGpInd := match env.find? gp with | some (.inductInfo _) => true | _ => false
          isGpInd && (pleaf == "mk" || pleaf == "noConfusion" || pleaf == "ctorIdx")
        | _ => false
    | _ => false

private def sameStringSet (a : Array String) (b : Array String) : Bool :=
  let da := dedupStrings a
  let db := dedupStrings b
  da.size == db.size && da.all (fun x => db.contains x) && db.all (fun x => da.contains x)

private def runHeaderMode (filePath : String) : IO UInt32 := do
  let (imports, errs) ← parseHeaderReport filePath
  let ok := errs.isEmpty
  IO.println ("{"
    ++ "\"mode\":\"header\","
    ++ "\"ok\":" ++ jsonBool ok ++ ","
    ++ "\"imports\":" ++ jsonStrArray imports ++ ","
    ++ "\"parse_errors\":" ++ jsonStrArray errs
    ++ "}")
  return if ok then 0 else 2

private def collectAxiomsBatch (env : Environment) (names : Array Name) : IO (Std.HashMap Name (Array String)) := do
  let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
  let st : Core.State := { env := env }
  let action : CoreM (Std.HashMap Name (Array String)) := do
    let mut out : Std.HashMap Name (Array String) := {}
    for cname in names do
      let axs ← Lean.collectAxioms cname
      out := out.insert cname (axs.map (fun a => a.toString))
    return out
  let (res, _) ← action.toIO ctx st
  return res

private def auditSingleModuleJson (modStr : String) (filePath : String) : IO (Bool × String) := do
  let (headerImports, headerErrs) ← parseHeaderReport filePath
  let modName := modStr.toName
  let env ← importModules #[{ module := modName }] {} (trustLevel := 0) (loadExts := false) (leakEnv := false)
  let mut targetIdx : Option Nat := none
  for i in [:env.header.moduleNames.size] do
    if env.header.moduleNames[i]! == modName then
      targetIdx := some i
  match targetIdx with
  | none =>
    return (false, "{"
      ++ "\"mode\":\"audit\",\"ok\":false,"
      ++ "\"error\":\"MODULE_NOT_IN_HEADER\","
      ++ "\"module\":" ++ jsonStr modStr
      ++ "}")
  | some idx =>
    let modData := env.header.moduleData[idx]!
    let constNames := modData.constNames
    let modImports := dedupStrings (modData.imports.map (fun imp => imp.module.toString))
    let importsMatch := sameStringSet headerImports modImports

    -- 1. 内核重放：在仅导入前置模块的洁净 Kernel.Environment 上重放本模块全部常量
    let mut replayOk := true
    let mut replayErr := ""
    try
      let baseEnv ← importModules modData.imports {} (trustLevel := 0) (loadExts := false) (leakEnv := false)
      let mut newConsts : Std.HashMap Name ConstantInfo := {}
      for cname in constNames do
        match env.find? cname with
        | some cinfo =>
          newConsts := newConsts.insert cname cinfo
        | none =>
          replayOk := false
          replayErr := "MISSING_CONSTANT:" ++ cname.toString
      if replayOk then
        let _ ← Kernel.Environment.replay newConsts baseEnv.toKernelEnv
    catch e =>
      replayOk := false
      replayErr := e.toString

    -- 2. 全常量公理闭包提取 + 模块序列化扩展条目与安全属性审计（彻底免疫 initialize 进程劫持）
    let axMap ← collectAxiomsBatch env constNames
    let csimpEntries := Compiler.CSimp.ext.ext.getModuleEntries env idx
    let regInitEntries := regularInitAttr.ext.getModuleEntries env idx
    let builtinInitEntries := builtinInitAttr.ext.getModuleEntries env idx
    let mut axiomDecls : Array String := #[]
    let mut opaqueDecls : Array String := #[]
    let mut unsafeDecls : Array String := #[]
    let mut implByDecls : Array String := #[]
    let mut externDecls : Array String := #[]
    let mut csimpDecls : Array String := #[]
    let mut initDecls : Array String := #[]
    let mut allAxioms : Array String := #[]
    let mut theoremEntries : Array String := #[]
    let mut defnNames : Array String := #[]
    let mut defnEntries : Array String := #[]
    let mut inductEntries : Array String := #[]
    let mut inductNames : Array String := #[]
    let mut hasEmptyInductive := false
    let mut hasIndexedInductive := false
    let mut nonemptyTargets : Array String := #[]
    let mut nonemptyTargetNames : Array String := #[]
    let mut hasVacuousTheorem := false

    for entryIdx in [:csimpEntries.size] do
      csimpDecls := csimpDecls.push (modStr ++ "#csimp_" ++ toString entryIdx)
    for entryIdx in [:regInitEntries.size] do
      initDecls := initDecls.push (modStr ++ "#init_" ++ toString entryIdx)
    for entryIdx in [:builtinInitEntries.size] do
      initDecls := initDecls.push (modStr ++ "#builtin_init_" ++ toString entryIdx)

    for cname in constNames do
      let cnameStr := cname.toString
      if (Compiler.getImplementedBy? env cname).isSome && !isAllowedAuxImplementedBy env cname then
        implByDecls := implByDecls.push cnameStr
      if isExtern env cname || (getExternAttrData? env cname).isSome then
        externDecls := externDecls.push cnameStr
      if (regularInitAttr.getParam? env cname).isSome || (builtinInitAttr.getParam? env cname).isSome then
        if !initDecls.contains cnameStr then
          initDecls := initDecls.push cnameStr

      let axStrs := axMap.getD cname #[]
      for a in axStrs do
        if !allAxioms.contains a then
          allAxioms := allAxioms.push a

      if let some cinfo := env.find? cname then
        if cinfo.isUnsafe && !isAllowedAuxUnsafe env cname then
          unsafeDecls := unsafeDecls.push cnameStr
        match cinfo with
        | .axiomInfo _ =>
          axiomDecls := axiomDecls.push cnameStr
        | .opaqueInfo _ =>
          opaqueDecls := opaqueDecls.push cnameStr
        | .inductInfo ind =>
          let ctors := (ind.ctors.map (fun c => c.toString)).toArray
          let ctorTypes := (ind.ctors.map (fun c =>
            match env.find? c with
            | some ci => toString ci.type
            | none => ""
          )).toArray
          inductNames := inductNames.push cnameStr
          if ctors.isEmpty then
            hasEmptyInductive := true
          if ind.numIndices > 0 then
            hasIndexedInductive := true
          inductEntries := inductEntries.push (
            "{\"name\":" ++ jsonStr cnameStr
            ++ ",\"is_private\":" ++ jsonBool (isPrivateName cname)
            ++ ",\"num_indices\":" ++ toString ind.numIndices
            ++ ",\"type_repr\":" ++ jsonStr (toString ind.type)
            ++ ",\"ctors\":" ++ jsonStrArray ctors
            ++ ",\"ctor_types\":" ++ jsonStrArray ctorTypes ++ "}"
          )
        | .defnInfo d =>
          if !isCompilerAuxConst env cname then
            defnNames := defnNames.push cnameStr
            defnEntries := defnEntries.push (
              "{\"name\":" ++ jsonStr cnameStr
              ++ ",\"type_repr\":" ++ jsonStr (toString d.type)
              ++ ",\"value_repr\":" ++ jsonStr (toString d.value) ++ "}"
            )
        | .thmInfo _ =>
          if let some tgt := extractStrictNonemptyTarget cinfo.type then
            nonemptyTargets := nonemptyTargets.push (tgt ++ ":" ++ cnameStr)
            if !nonemptyTargetNames.contains tgt then
              nonemptyTargetNames := nonemptyTargetNames.push tgt
          if !isCompilerAuxConst env cname then
            let typeStr := toString cinfo.type
            let falseHyp := hasFalseHypothesis cinfo.type
            let trivTrue := isTrivialTrueConclusion cinfo.type
            if falseHyp || trivTrue then
              hasVacuousTheorem := true
            theoremEntries := theoremEntries.push (
              "{\"name\":" ++ jsonStr cnameStr
              ++ ",\"axioms\":" ++ jsonStrArray axStrs
              ++ ",\"has_false_hyp\":" ++ jsonBool falseHyp
              ++ ",\"trivial_true\":" ++ jsonBool trivTrue
              ++ ",\"type_repr\":" ++ jsonStr typeStr
              ++ "}"
            )
        | _ => pure ()

    let allowedAxiomsOk := allAxioms.all (fun a => a == "propext" || a == "Classical.choice" || a == "Quot.sound")
    let noForbiddenDecls :=
      axiomDecls.isEmpty
      && opaqueDecls.isEmpty
      && unsafeDecls.isEmpty
      && implByDecls.isEmpty
      && externDecls.isEmpty
      && csimpDecls.isEmpty
      && initDecls.isEmpty
    let inductsOk := !hasEmptyInductive && !hasIndexedInductive && inductNames.all (fun n => nonemptyTargetNames.contains n)
    let ok :=
      headerErrs.isEmpty
      && importsMatch
      && replayOk
      && noForbiddenDecls
      && allowedAxiomsOk
      && !hasVacuousTheorem
      && inductsOk
    let jsonOut := "{"
      ++ "\"mode\":\"audit\","
      ++ "\"ok\":" ++ jsonBool ok ++ ","
      ++ "\"module\":" ++ jsonStr modStr ++ ","
      ++ "\"header_imports\":" ++ jsonStrArray headerImports ++ ","
      ++ "\"header_errors\":" ++ jsonStrArray headerErrs ++ ","
      ++ "\"module_imports\":" ++ jsonStrArray modImports ++ ","
      ++ "\"imports_match\":" ++ jsonBool importsMatch ++ ","
      ++ "\"constant_count\":" ++ toString constNames.size ++ ","
      ++ "\"replay_ok\":" ++ jsonBool replayOk ++ ","
      ++ "\"replay_error\":" ++ jsonStr replayErr ++ ","
      ++ "\"axiom_decls\":" ++ jsonStrArray axiomDecls ++ ","
      ++ "\"opaque_decls\":" ++ jsonStrArray opaqueDecls ++ ","
      ++ "\"unsafe_decls\":" ++ jsonStrArray unsafeDecls ++ ","
      ++ "\"implemented_by_decls\":" ++ jsonStrArray implByDecls ++ ","
      ++ "\"extern_decls\":" ++ jsonStrArray externDecls ++ ","
      ++ "\"csimp_decls\":" ++ jsonStrArray csimpDecls ++ ","
      ++ "\"init_decls\":" ++ jsonStrArray initDecls ++ ","
      ++ "\"all_axioms\":" ++ jsonStrArray allAxioms ++ ","
      ++ "\"nonempty_targets\":" ++ jsonStrArray nonemptyTargets ++ ","
      ++ "\"defn_names\":" ++ jsonStrArray defnNames ++ ","
      ++ "\"defns\":[" ++ String.intercalate "," defnEntries.toList ++ "],"
      ++ "\"inductives\":[" ++ String.intercalate "," inductEntries.toList ++ "],"
      ++ "\"theorems\":[" ++ String.intercalate "," theoremEntries.toList ++ "]"
      ++ "}"
    return (ok, jsonOut)

private def runAuditMode (modStr : String) (filePath : String) : IO UInt32 := do
  initSearchPath (← findSysroot)
  let (ok, jsonOut) ← auditSingleModuleJson modStr filePath
  IO.println jsonOut
  return if ok then 0 else 2

private def parsePairs : List String → Option (List (String × String))
  | [] => some []
  | m :: f :: rest => do
    let tail ← parsePairs rest
    return (m, f) :: tail
  | _ => none

private def runHeaderBatchMode (files : List String) : IO UInt32 := do
  if files.isEmpty then
    IO.println "{\"mode\":\"header-batch\",\"ok\":false,\"error\":\"EMPTY_BATCH\",\"files\":[]}"
    return 2
  let mut allOk := true
  let mut items : Array String := #[]
  for fp in files do
    let (imports, errs) ← parseHeaderReport fp
    let ok := errs.isEmpty
    if !ok then allOk := false
    items := items.push (
      "{\"file\":" ++ jsonStr fp
      ++ ",\"ok\":" ++ jsonBool ok
      ++ ",\"imports\":" ++ jsonStrArray imports
      ++ ",\"parse_errors\":" ++ jsonStrArray errs
      ++ "}"
    )
  IO.println ("{\"mode\":\"header-batch\",\"ok\":" ++ jsonBool allOk
    ++ ",\"files\":[" ++ String.intercalate "," items.toList ++ "]}")
  return if allOk then 0 else 2

private def runAuditBatchMode (args : List String) : IO UInt32 := do
  if args.isEmpty then
    IO.println "{\"mode\":\"audit-batch\",\"ok\":false,\"error\":\"EMPTY_BATCH\",\"modules\":[]}"
    return 2
  match parsePairs args with
  | none =>
    IO.eprintln "Usage: KernelAudit.lean audit-batch <Mod1> <File1> [<Mod2> <File2> ...]"
    return 2
  | some pairs =>
    initSearchPath (← findSysroot)
    let mut allOk := true
    let mut items : Array String := #[]
    for (m, f) in pairs do
      let (ok, j) ← auditSingleModuleJson m f
      if !ok then allOk := false
      items := items.push j
    IO.println ("{\"mode\":\"audit-batch\",\"ok\":" ++ jsonBool allOk
      ++ ",\"modules\":[" ++ String.intercalate "," items.toList ++ "]}")
    return if allOk then 0 else 2

def main (args : List String) : IO UInt32 := do
  match args with
  | ["header", filePath] => runHeaderMode filePath
  | "header-batch" :: rest => runHeaderBatchMode rest
  | ["audit", modStr, filePath] => runAuditMode modStr filePath
  | "audit-batch" :: rest => runAuditBatchMode rest
  | _ =>
    IO.eprintln "Usage: KernelAudit.lean header <file> | header-batch <f...> | audit <Mod> <file> | audit-batch <Mod> <file>..."
    return 2
