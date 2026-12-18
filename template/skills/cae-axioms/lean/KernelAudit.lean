-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  KernelAudit.lean
  基于 Lean 4.36.0 内置核心的独立内核审计脚本（不依赖外部包，不执行模块初始化器）：
  1. `header` / `header-batch`：调用 Lean.Parser.parseHeader 解析文件头部导入与语法错误；
  2. `audit` / `audit-batch`：
     - 在 trustLevel := 0 与 loadExts := false 条件下加载现编 .olean；
     - 校核头部与模块导入白名单：
       * CoreSignatures 仅允许 Init；
       * GeneratedLexicon 仅允许 Init 与 CoreSignatures；
       * CaseWitnesses 仅允许 Init、CoreSignatures 与 GeneratedLexicon；
       * 外部课题目标模块允许 Init 与上述内置模块；
     - 对目标模块全部常量执行 Lean.Kernel.Environment.replay 内核重放；
     - 拦截自定义 axiomInfo、opaqueInfo、isUnsafe、implemented_by、extern、csimp 与初始化属性；
     - 运行 Lean.collectAxioms，要求公理闭包仅限于 {propext, Classical.choice, Quot.sound}；
     - 在内核 Expr 层递归检查全部用户归纳类型、构造函数字段类型、定义类型与定义体、以及定理类型（含 private 用户声明），要求全部绑定均为显式 BinderInfo.default（出现 {}、⦃⦄ 或 [] 即判不通过）；
     - 校验每个归纳结构体存在公开零前提 Nonempty 可满足性定理（拒绝 private 定理）；
     - 校验结构体零孤立死字段（dead_struct_fields）：对含至少一个 Prop 约束字段的用户结构体，要求全部非 Prop 承载数据字段均直接或传递参与至少一个 Prop 约束字段；
     - 校验公开定理零未使用值/前提参数（unused_premise_decls），拦截传入冗余假设参数拼凑伪依赖；
     - 在可判定的语法范围内拦截退化定理（vacuous_decls）；
     - 输出每个公开定义与定理在内核 Expr 中引用的 CaeAxioms.* 常量集合（decl_used_constants），供词表依赖核对。
  发现任一违规即输出 ok=false 并返回退出码 2。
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

private def jsonStrMapOfArrays (entries : Array (String × Array String)) : String :=
  "{" ++ String.intercalate "," (entries.toList.map fun (k, vs) => jsonStr k ++ ":" ++ jsonStrArray vs) ++ "}"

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

private def isAllowedAuxImplementedBy (env : Environment) (cname : Name) : Bool :=
  match cname with
  | .str parent "ctorIdx" =>
    match env.find? parent with
    | some (.inductInfo ind) =>
      let impl := Name.str cname "_impl"
      !ind.isUnsafe && Compiler.getImplementedBy? env cname == some impl
        && (declRangeExt.find? (level := .server) env cname).isNone
        && (declRangeExt.find? (level := .server) env impl).isNone
    | _ => false
  | _ => false

private def isAllowedAuxUnsafe (env : Environment) (cname : Name) : Bool :=
  match cname with
  | .str parent "_impl" => isAllowedAuxImplementedBy env parent
  | _ => false

private def stripLambdas : Expr → Expr
  | .lam _ _ body _ => stripLambdas body
  | e => e

private def collectForallBinderNamesAfter : Nat → Expr → Array Name
  | 0, .forallE n _ body _ => #[n] ++ collectForallBinderNamesAfter 0 body
  | k + 1, .forallE _ _ body _ => collectForallBinderNamesAfter k body
  | _, _ => #[]

private def dropForallBinders : Nat → Expr → Expr
  | 0, e => e
  | k + 1, .forallE _ _ body _ => dropForallBinders k body
  | _, e => e

private def isKernelStructProj (env : Environment) (cname : Name) (val : Expr) : Bool :=
  if env.isProjectionFn cname then
    true
  else
    match cname, stripLambdas val with
    | .str parent fieldStr, .proj pName _ (.bvar 0) =>
      if pName != parent then
        false
      else
        match env.find? parent with
        | some (.inductInfo ind) =>
          match ind.ctors with
          | [ctorName] =>
            match env.find? ctorName with
            | some ctorCi =>
              let fieldNames := collectForallBinderNamesAfter ind.numParams ctorCi.type
              fieldNames.any (fun fn => fn == Name.mkSimple fieldStr)
            | none => false
          | _ => false
        | _ => false
    | _, _ => false

private def isInductiveCompilerAuxName (env : Environment) (cname : Name) : Bool :=
  match cname with
  | .str parent suffix =>
    match env.find? parent with
    | some (.inductInfo _) =>
      suffix == "noConfusion"
        || suffix == "noConfusionType"
        || suffix == "ctorIdx"
        || suffix == "recOn"
        || suffix == "casesOn"
        || suffix == "below"
        || suffix == "brecOn"
        || suffix == "binductionOn"
        || suffix == "_sizeOf_1"
        || suffix == "_sizeOf_inst"
    | some (.ctorInfo _) =>
      suffix == "inj"
        || suffix == "injEq"
        || suffix == "sizeOf_spec"
        || suffix == "_flat_ctor"
    | _ => false
  | _ => false

private def hasNonDefaultBinderInForallSpine : Expr → Bool
  | .forallE _ dom body bi =>
    if bi != .default then true
    else hasNonDefaultBinderInForallSpine dom || hasNonDefaultBinderInForallSpine body
  | .lam _ dom body bi =>
    if bi != .default then true
    else hasNonDefaultBinderInForallSpine dom || hasNonDefaultBinderInForallSpine body
  | .app fn arg =>
    hasNonDefaultBinderInForallSpine fn || hasNonDefaultBinderInForallSpine arg
  | .letE _ t v body _ =>
    hasNonDefaultBinderInForallSpine t || hasNonDefaultBinderInForallSpine v || hasNonDefaultBinderInForallSpine body
  | .mdata _ e =>
    hasNonDefaultBinderInForallSpine e
  | .proj _ _ e =>
    hasNonDefaultBinderInForallSpine e
  | _ => false

private def isAllowedImportForModule (modStr imp : String) : Bool :=
  if modStr == "CoreSignatures" then
    imp == "Init"
  else if modStr == "GeneratedLexicon" then
    imp == "Init" || imp == "CoreSignatures"
  else if modStr == "CaseWitnesses" then
    imp == "Init" || imp == "CoreSignatures" || imp == "GeneratedLexicon"
  else
    imp == "Init" || imp == "CoreSignatures" || imp == "GeneratedLexicon" || imp == "CaseWitnesses"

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

private def isNegationOf (a b : Expr) : Bool :=
  let fnA := a.getAppFn
  let argsA := a.getAppArgs
  if fnA.constName? == some ``Not && argsA.size == 1 && argsA[0]! == b then
    true
  else
    let fnB := b.getAppFn
    let argsB := b.getAppArgs
    fnB.constName? == some ``Not && argsB.size == 1 && argsB[0]! == a

private def collectConjuncts : Nat → Expr → Array Expr
  | 0, e => #[e]
  | fuel + 1, e =>
    let fn := e.getAppFn
    let args := e.getAppArgs
    if fn.constName? == some ``And && args.size == 2 then
      #[e] ++ collectConjuncts fuel args[0]! ++ collectConjuncts fuel args[1]!
    else
      #[e]

private def hasComplementaryPair (xs : Array Expr) : Bool :=
  Id.run do
    for i in [:xs.size] do
      for j in [i + 1:xs.size] do
        if isNegationOf xs[i]! xs[j]! then
          return true
    return false

mutual
private def isTrivialTrueExpr : Nat → Expr → Bool
  | 0, _ => false
  | fuel + 1, e =>
    let fn := e.getAppFn
    let args := e.getAppArgs
    if fn.constName? == some ``True || fn.constName? == some ``PUnit || fn.constName? == some ``Unit then
      true
    else if fn.constName? == some ``Eq && args.size == 3 then
      args[1]! == args[2]!
    else if fn.constName? == some ``Iff && args.size == 2 then
      args[0]! == args[1]!
    else if fn.constName? == some ``And && args.size == 2 then
      isTrivialTrueExpr fuel args[0]! && isTrivialTrueExpr fuel args[1]!
    else if fn.constName? == some ``Or && args.size == 2 then
      isTrivialTrueExpr fuel args[0]! || isTrivialTrueExpr fuel args[1]!
    else if fn.constName? == some ``Not && args.size == 1 then
      isDefinitelyFalseExpr fuel args[0]!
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
    else if fn.constName? == some ``And && args.size == 2 then
      isDefinitelyFalseExpr fuel args[0]!
        || isDefinitelyFalseExpr fuel args[1]!
        || hasComplementaryPair (collectConjuncts fuel e)
    else if fn.constName? == some ``Or && args.size == 2 then
      isDefinitelyFalseExpr fuel args[0]! && isDefinitelyFalseExpr fuel args[1]!
    else if fn.constName? == some ``Iff && args.size == 2 then
      (isTrivialTrueExpr fuel args[0]! && isDefinitelyFalseExpr fuel args[1]!)
        || (isDefinitelyFalseExpr fuel args[0]! && isTrivialTrueExpr fuel args[1]!)
    else if (fn.constName? == some ``id || fn.constName? == some ``Id) && args.size >= 2 then
      isDefinitelyFalseExpr fuel args[args.size - 1]!
    else
      false
end

private def hasFalseHypothesisAux (seenHyps : Array Expr) : Expr → Bool
  | .forallE _ dom body _ =>
    let conjs := collectConjuncts 32 dom
    let anyFalse := isDefinitelyFalseExpr 32 dom || conjs.any (fun c => isDefinitelyFalseExpr 32 c)
    let internalContra := hasComplementaryPair conjs
    let crossContra := conjs.any (fun c => seenHyps.any (fun h => isNegationOf c h))
    if anyFalse || internalContra || crossContra then
      true
    else
      let merged := seenHyps ++ conjs
      let lifted := merged.map (fun h => h.liftLooseBVars 0 1)
      hasFalseHypothesisAux lifted body
  | _ => false

private def hasFalseHypothesis (e : Expr) : Bool :=
  hasFalseHypothesisAux #[] e

private def isTrivialTrueConclusionAux (seenHyps : Array Expr) : Expr → Bool
  | .forallE _ dom body _ =>
    let merged := seenHyps.push dom
    let lifted := merged.map (fun h => h.liftLooseBVars 0 1)
    isTrivialTrueConclusionAux lifted body
  | e => isTrivialTrueExpr 32 e || seenHyps.any (fun h => h == e)

private def isTrivialTrueConclusion (e : Expr) : Bool :=
  isTrivialTrueConclusionAux #[] e

private def isModulePrivate (_modName cname : Name) : Bool :=
  (privatePrefix? cname).isSome

private def isInternalAuxComponent (s : String) : Bool :=
  s.startsWith "match_"
    || s.startsWith "_proof_"
    || s.startsWith "_unsafe_rec"
    || s.startsWith "_sunfold"
    || s.startsWith "_unary"
    || s.startsWith "_main"
    || s == "_f"
    || s.startsWith "eq_"

private def hasInternalAuxPart : Name → Bool
  | .anonymous => false
  | .num parent _ => hasInternalAuxPart parent
  | .str parent s => isInternalAuxComponent s || hasInternalAuxPart parent

private def isCompilerAuxConst (env : Environment) (cname : Name) (val : Expr) : Bool :=
  (hasInternalAuxPart cname && (declRangeExt.find? (level := .server) env cname).isNone)
    || isAllowedAuxImplementedBy env cname
    || isAllowedAuxUnsafe env cname
    || isKernelStructProj env cname val
    || isInductiveCompilerAuxName env cname
    || isAuxRecursor env cname
    || isNoConfusion env cname
    || Meta.isMatcherCore env cname

private def sameStringSet (a : Array String) (b : Array String) : Bool :=
  let da := dedupStrings a
  let db := dedupStrings b
  da.size == db.size && da.all (fun x => db.contains x) && db.all (fun x => da.contains x)

private def isArithCarrierName (s : String) : Bool :=
  s == "Int" || s.startsWith "Int."
    || s == "Nat" || s.startsWith "Nat."
    || s == "Float" || s.startsWith "Float."
    || s == "UInt8" || s == "UInt16" || s == "UInt32" || s == "UInt64" || s == "USize"

private def collectArithCarriersAux (env : Environment) (modName : Name) :
    Nat → Array Name → Array String → Expr → (Array Name × Array String)
  | 0, visited, acc, _ => (visited, acc)
  | fuel + 1, visited, acc, e =>
    e.getUsedConstants.foldl (init := (visited, acc)) fun (vis, out) n =>
      let s := n.toString
      let out1 := if isArithCarrierName s && !out.contains s then out.push s else out
      if isModulePrivate modName n && !vis.contains n then
        let vis1 := vis.push n
        match env.find? n with
        | some cinfo =>
          let (vis2, out2) := collectArithCarriersAux env modName fuel vis1 out1 cinfo.type
          match cinfo.value? with
          | some v => collectArithCarriersAux env modName fuel vis2 out2 v
          | none => (vis2, out2)
        | none => (vis1, out1)
      else
        (vis, out1)

private def collectArithCarriers (env : Environment) (modName : Name) (e : Expr) : Array String :=
  (collectArithCarriersAux env modName 16 #[] #[] e).2

private partial def collectExprStructProjs (env : Environment) (acc : Array String) : Expr → Array String
  | .proj sName idx inner =>
    let tag := sName.toString ++ "#" ++ toString idx
    let acc1 := if !acc.contains tag then acc.push tag else acc
    collectExprStructProjs env acc1 inner
  | .const cName _ =>
    match env.getProjectionFnInfo? cName with
    | some pinfo =>
      let indName := match env.find? pinfo.ctorName with
        | some (.ctorInfo ci) => ci.induct
        | _ => cName.getPrefix
      let tag := indName.toString ++ "#" ++ toString pinfo.i
      if !acc.contains tag then acc.push tag else acc
    | none => acc
  | .app fn arg => collectExprStructProjs env (collectExprStructProjs env acc fn) arg
  | .lam _ t b _ => collectExprStructProjs env (collectExprStructProjs env acc t) b
  | .forallE _ t b _ => collectExprStructProjs env (collectExprStructProjs env acc t) b
  | .letE _ t v b _ => collectExprStructProjs env (collectExprStructProjs env (collectExprStructProjs env acc t) v) b
  | .mdata _ inner => collectExprStructProjs env acc inner
  | _ => acc

private def findUnreferencedPropFieldsMeta (ind : InductiveVal) (usedProjTags : Array String) : MetaM (Array String) := do
  match ind.ctors with
  | [ctorName] =>
    let env ← getEnv
    match env.find? ctorName with
    | some ctorCi =>
      Meta.forallTelescope ctorCi.type fun xs _ => do
        if xs.size <= ind.numParams then
          return #[]
        let fieldVars := xs[ind.numParams:].toArray
        let mut unref : Array String := #[]
        for i in [:fieldVars.size] do
          let fv := fieldVars[i]!
          let fdecl ← fv.fvarId!.getDecl
          let ftype ← Meta.inferType fv
          if ← Meta.isProp ftype then
            let tag := ind.name.toString ++ "#" ++ toString i
            if !usedProjTags.contains tag then
              unref := unref.push (ind.name.toString ++ "." ++ fdecl.userName.toString)
        return unref
    | none => return #[]
  | _ => return #[]

private def findUnreferencedPropFieldsBatch (env : Environment) (inducts : Array InductiveVal) (usedProjTags : Array String) : IO (Array String) := do
  let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
  let st : Core.State := { env := env }
  let action : CoreM (Array String) := do
    let mut out : Array String := #[]
    for ind in inducts do
      let unrefs ← (findUnreferencedPropFieldsMeta ind usedProjTags).run'
      for u in unrefs do
        if !out.contains u then
          out := out.push u
    return out
  let (res, _) ← action.toIO ctx st
  return res

private def collectCaeConstsAux (env : Environment) (modName : Name) :
    Nat → Array Name → Array String → Expr → (Array Name × Array String)
  | 0, visited, acc, _ => (visited, acc)
  | fuel + 1, visited, acc, e =>
    e.getUsedConstants.foldl (init := (visited, acc)) fun (vis, out) n =>
      let s := n.toString
      let out1 := if s.startsWith "CaeAxioms." && !out.contains s then out.push s else out
      if isModulePrivate modName n && !vis.contains n then
        let vis1 := vis.push n
        match env.find? n with
        | some cinfo =>
          let (vis2, out2) := collectCaeConstsAux env modName fuel vis1 out1 cinfo.type
          match cinfo.value? with
          | some v => collectCaeConstsAux env modName fuel vis2 out2 v
          | none => (vis2, out2)
        | none => (vis1, out1)
      else
        (vis, out1)

private def collectCaeConsts (env : Environment) (modName : Name) (e : Expr) : Array String :=
  (collectCaeConstsAux env modName 16 #[] #[] e).2

private def exprUsesFVarLive (fv : FVarId) : Expr → Bool
  | .fvar id => id == fv
  | .app fn arg => exprUsesFVarLive fv fn || exprUsesFVarLive fv arg
  | .lam _ t b _ => exprUsesFVarLive fv t || exprUsesFVarLive fv b
  | .forallE _ t b _ => exprUsesFVarLive fv t || exprUsesFVarLive fv b
  | .letE _ t v b _ =>
    exprUsesFVarLive fv t
      || (b.hasLooseBVar 0 && exprUsesFVarLive fv v)
      || exprUsesFVarLive fv b
  | .mdata _ inner => exprUsesFVarLive fv inner
  | .proj _ _ inner => exprUsesFVarLive fv inner
  | _ => false

private def findDeadStructFieldsMeta (ind : InductiveVal) : MetaM (Array String) := do
  match ind.ctors with
  | [ctorName] =>
    let env ← getEnv
    match env.find? ctorName with
    | some ctorCi =>
      Meta.forallTelescope ctorCi.type fun xs _ => do
        if xs.size <= ind.numParams then
          return #[]
        let fieldVars := xs[ind.numParams:].toArray
        let m := fieldVars.size
        let mut fieldNames : Array String := #[]
        let mut fieldTypes : Array Expr := #[]
        let mut isPropArr : Array Bool := #[]
        let mut liveRoots : Array Bool := #[]
        for i in [:m] do
          let fv := fieldVars[i]!
          let fdecl ← fv.fvarId!.getDecl
          let ftype ← Meta.inferType fv
          let isP ← Meta.isProp ftype
          let isTriv := isP && isTrivialTrueConclusion ftype
          fieldNames := fieldNames.push fdecl.userName.toString
          fieldTypes := fieldTypes.push ftype
          isPropArr := isPropArr.push isP
          liveRoots := liveRoots.push (isP && !isTriv)
        if !(isPropArr.any (fun b => b)) then
          return #[]
        let mut live : Array Bool := liveRoots
        let mut changed := true
        while changed do
          changed := false
          for k in [:m] do
            if live[k]! then
              let ftype := fieldTypes[k]!
              for j in [:k] do
                if !live[j]! && ftype.containsFVar fieldVars[j]!.fvarId! then
                  live := live.set! j true
                  changed := true
        let mut dead : Array String := #[]
        for j in [:m] do
          if !live[j]! then
            dead := dead.push (ind.name.toString ++ "." ++ fieldNames[j]!)
        return dead
    | none => return #[]
  | _ => return #[]

private def findDeadStructFieldsBatch (env : Environment) (inducts : Array InductiveVal) : IO (Array String) := do
  let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
  let st : Core.State := { env := env }
  let action : CoreM (Array String) := do
    let mut out : Array String := #[]
    for ind in inducts do
      let deadFs ← (findDeadStructFieldsMeta ind).run'
      for df in deadFs do
        if !out.contains df then
          out := out.push df
    return out
  let (res, _) ← action.toIO ctx st
  return res

private def isUserStructDomMeta (dom : Expr) : MetaM Bool := do
  let env ← getEnv
  let domW ← Meta.whnf dom
  match domW.getAppFn.constName? with
  | some n =>
    match env.find? n with
    | some (.inductInfo ind) =>
      if ind.ctors.length != 1 then
        return false
      else
        match env.getModuleIdxFor? n with
        | none => return true
        | some idx =>
          let mname := env.header.moduleNames[idx.toNat]!.toString
          return !(mname == "Init" || mname.startsWith "Init." || mname == "Std" || mname.startsWith "Std.")
    | _ => return false
  | none => return false

private partial def hasUnusedPremiseMeta (e : Expr) : MetaM Bool := do
  match e with
  | .mdata _ inner => hasUnusedPremiseMeta inner
  | .letE n t v body _ =>
    Meta.withLetDecl n t v fun fv =>
      hasUnusedPremiseMeta (body.instantiate1 fv)
  | .lam _ _ _ _ =>
    Meta.lambdaTelescope e fun xs body => do
      for i in [:xs.size] do
        let fv := xs[i]!
        let dom ← Meta.inferType fv
        let isP ← Meta.isProp dom
        let isS ← if isP then pure false else isUserStructDomMeta dom
        if isP || isS then
          let mut used := exprUsesFVarLive fv.fvarId! body
          if !used then
            for j in [i + 1 : xs.size] do
              let laterDom ← Meta.inferType xs[j]!
              if exprUsesFVarLive fv.fvarId! laterDom then
                used := true
          if !used then
            return true
      return false
  | _ => return false

private def findUnusedPremisesBatch (env : Environment) (thms : Array (String × Expr)) : IO (Array String) := do
  let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
  let st : Core.State := { env := env }
  let action : CoreM (Array String) := do
    let mut out : Array String := #[]
    for (cnameStr, val) in thms do
      let bad ← (hasUnusedPremiseMeta val).run'
      if bad && !out.contains cnameStr then
        out := out.push cnameStr
    return out
  let (res, _) ← action.toIO ctx st
  return res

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
    let inventoryOk := modData.constants.map (·.name) == constNames
    let modImports := dedupStrings (modData.imports.map (fun imp => imp.module.toString))
    let importsMatch := sameStringSet headerImports modImports
    let importsAllowed := modImports.all (fun imp => isAllowedImportForModule modStr imp)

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
      if newConsts.size != constNames.size then
        replayOk := false
        replayErr := "INCOMPLETE_CONSTANT_SET"
      if replayOk then
        let _ ← Kernel.Environment.replay newConsts baseEnv.toKernelEnv
    catch e =>
      replayOk := false
      replayErr := e.toString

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
    let mut implicitBinderDecls : Array String := #[]
    let mut deadStructFields : Array String := #[]
    let mut userInducts : Array InductiveVal := #[]
    let mut publicThmVals : Array (String × Expr) := #[]
    let mut unusedPremiseDecls : Array String := #[]
    let mut declUsedConsts : Array (String × Array String) := #[]
    let mut declUsedArith : Array (String × Array String) := #[]
    let mut usedProjTags : Array String := #[]
    let mut unreferencedPropFields : Array String := #[]
    let mut allAxioms : Array String := #[]
    let mut theoremCount : Nat := 0
    let mut theoremNames : Array String := #[]
    let mut inductNames : Array String := #[]
    let mut hasEmptyInductive := false
    let mut hasIndexedInductive := false
    let mut nonemptyTargets : Array String := #[]
    let mut nonemptyTargetNames : Array String := #[]
    let mut hasVacuousTheorem := false
    let mut vacuousDecls : Array String := #[]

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
          inductNames := inductNames.push cnameStr
          if ctors.isEmpty then
            hasEmptyInductive := true
          if ind.numIndices > 0 then
            hasIndexedInductive := true
          if hasNonDefaultBinderInForallSpine ind.type then
            if !implicitBinderDecls.contains cnameStr then
              implicitBinderDecls := implicitBinderDecls.push cnameStr
          userInducts := userInducts.push ind
          if !isModulePrivate modName cname then
            let usedInInd := match ind.ctors with
              | [ctorName] =>
                match env.find? ctorName with
                | some ctorCi => dedupStrings (collectCaeConsts env modName ind.type ++ collectCaeConsts env modName ctorCi.type)
                | none => collectCaeConsts env modName ind.type
              | _ => collectCaeConsts env modName ind.type
            declUsedConsts := declUsedConsts.push (cnameStr, usedInInd)
        | .ctorInfo ctor =>
          let fieldType := dropForallBinders ctor.numParams ctor.type
          if hasNonDefaultBinderInForallSpine fieldType then
            if !implicitBinderDecls.contains cnameStr then
              implicitBinderDecls := implicitBinderDecls.push cnameStr
        | .defnInfo d =>
          if !isCompilerAuxConst env cname d.value then
            if hasNonDefaultBinderInForallSpine d.type || hasNonDefaultBinderInForallSpine d.value then
              if !implicitBinderDecls.contains cnameStr then
                implicitBinderDecls := implicitBinderDecls.push cnameStr
            if !isModulePrivate modName cname then
              let used := dedupStrings (collectCaeConsts env modName d.type ++ collectCaeConsts env modName d.value)
              declUsedConsts := declUsedConsts.push (cnameStr, used)
              let arith := dedupStrings (collectArithCarriers env modName d.type ++ collectArithCarriers env modName d.value)
              if !arith.isEmpty then
                declUsedArith := declUsedArith.push (cnameStr, arith)
              usedProjTags := collectExprStructProjs env (collectExprStructProjs env usedProjTags d.type) d.value
        | .thmInfo t =>
          if !isCompilerAuxConst env cname t.value then
            if hasNonDefaultBinderInForallSpine cinfo.type then
              if !implicitBinderDecls.contains cnameStr then
                implicitBinderDecls := implicitBinderDecls.push cnameStr
            if !isModulePrivate modName cname then
              let isNonemptyWitness := (extractStrictNonemptyTarget cinfo.type).isSome
              if let some tgt := extractStrictNonemptyTarget cinfo.type then
                nonemptyTargets := nonemptyTargets.push (tgt ++ ":" ++ cnameStr)
                if !nonemptyTargetNames.contains tgt then
                  nonemptyTargetNames := nonemptyTargetNames.push tgt
              theoremCount := theoremCount + 1
              theoremNames := theoremNames.push cnameStr
              let falseHyp := hasFalseHypothesis cinfo.type
              let trivTrue := isTrivialTrueConclusion cinfo.type
              if falseHyp || trivTrue then
                hasVacuousTheorem := true
                vacuousDecls := vacuousDecls.push cnameStr
              if !isNonemptyWitness then
                publicThmVals := publicThmVals.push (cnameStr, t.value)
              let used := dedupStrings (collectCaeConsts env modName t.type ++ collectCaeConsts env modName t.value)
              declUsedConsts := declUsedConsts.push (cnameStr, used)
              let arith := dedupStrings (collectArithCarriers env modName t.type ++ collectArithCarriers env modName t.value)
              if !arith.isEmpty then
                declUsedArith := declUsedArith.push (cnameStr, arith)
              if !isNonemptyWitness then
                usedProjTags := collectExprStructProjs env (collectExprStructProjs env usedProjTags t.type) t.value
        | _ => pure ()

    deadStructFields ← findDeadStructFieldsBatch env userInducts
    unreferencedPropFields ← findUnreferencedPropFieldsBatch env userInducts usedProjTags
    unusedPremiseDecls ← findUnusedPremisesBatch env publicThmVals

    let allowedAxiomsOk := allAxioms.all (fun a => a == "propext" || a == "Classical.choice" || a == "Quot.sound")
    let noForbiddenDecls :=
      axiomDecls.isEmpty
      && opaqueDecls.isEmpty
      && unsafeDecls.isEmpty
      && implByDecls.isEmpty
      && externDecls.isEmpty
      && csimpDecls.isEmpty
      && initDecls.isEmpty
      && implicitBinderDecls.isEmpty
      && deadStructFields.isEmpty
      && unusedPremiseDecls.isEmpty
    let inductsOk := !hasEmptyInductive && !hasIndexedInductive && inductNames.all (fun n => nonemptyTargetNames.contains n)
    let ok :=
      headerErrs.isEmpty
      && importsMatch
      && importsAllowed
      && inventoryOk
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
      ++ "\"imports_allowed\":" ++ jsonBool importsAllowed ++ ","
      ++ "\"constant_count\":" ++ toString constNames.size ++ ","
      ++ "\"theorem_count\":" ++ toString theoremCount ++ ","
      ++ "\"theorem_names\":" ++ jsonStrArray theoremNames ++ ","
      ++ "\"replay_ok\":" ++ jsonBool replayOk ++ ","
      ++ "\"replay_error\":" ++ jsonStr replayErr ++ ","
      ++ "\"axiom_decls\":" ++ jsonStrArray axiomDecls ++ ","
      ++ "\"opaque_decls\":" ++ jsonStrArray opaqueDecls ++ ","
      ++ "\"unsafe_decls\":" ++ jsonStrArray unsafeDecls ++ ","
      ++ "\"implemented_by_decls\":" ++ jsonStrArray implByDecls ++ ","
      ++ "\"extern_decls\":" ++ jsonStrArray externDecls ++ ","
      ++ "\"csimp_decls\":" ++ jsonStrArray csimpDecls ++ ","
      ++ "\"init_decls\":" ++ jsonStrArray initDecls ++ ","
      ++ "\"implicit_binder_decls\":" ++ jsonStrArray implicitBinderDecls ++ ","
      ++ "\"dead_struct_fields\":" ++ jsonStrArray deadStructFields ++ ","
      ++ "\"unreferenced_prop_fields\":" ++ jsonStrArray unreferencedPropFields ++ ","
      ++ "\"unused_premise_decls\":" ++ jsonStrArray unusedPremiseDecls ++ ","
      ++ "\"vacuous_decls\":" ++ jsonStrArray vacuousDecls ++ ","
      ++ "\"all_axioms\":" ++ jsonStrArray allAxioms ++ ","
      ++ "\"inductives\":" ++ jsonStrArray inductNames ++ ","
      ++ "\"nonempty_targets\":" ++ jsonStrArray nonemptyTargets ++ ","
      ++ "\"decl_used_constants\":" ++ jsonStrMapOfArrays declUsedConsts ++ ","
      ++ "\"decl_used_arith_carriers\":" ++ jsonStrMapOfArrays declUsedArith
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
