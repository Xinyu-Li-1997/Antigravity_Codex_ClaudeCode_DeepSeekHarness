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
     - 校验每个归纳结构体存在公开零前提 Nonempty 可满足性定理（拒绝 private 定理及含 Empty、PEmpty、Unit、PUnit、False、True、Fin 0、Fin 1 或包裹退化载体的 PLift、ULift 实例）；
     - 校验结构体零孤立死字段（dead_struct_fields）：对含至少一个 Prop 约束字段的用户结构体，要求全部非 Prop 承载数据字段均直接或传递参与至少一个 Prop 约束字段；
     - 校验显式绑定公开定理零未使用结构体值参数与前提参数（unused_premise_decls），并核验结构体 Prop 约束字段零未引用闲置（unreferenced_prop_fields），拦截传入冗余假设参数拼凑伪依赖；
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
        || suffix == "ctorElim"
        || suffix == "ctorElimType"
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
        || suffix == "congr_simp"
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
    || n == ``Empty || n == ``PEmpty || n == ``False || n == ``True || n == ``Fin
    || n == ``PLift || n == ``ULift

private def stripForallCodomain : Expr → Expr
  | .forallE _ _ body _ => stripForallCodomain body
  | .mdata _ inner => stripForallCodomain inner
  | e => e

private def betaNormalize : Nat → Expr → Expr
  | 0, e => e.consumeMData
  | fuel + 1, e =>
    match e.consumeMData with
    | .app fn arg =>
      let fn' := betaNormalize fuel fn
      let arg' := betaNormalize fuel arg
      match fn' with
      | .lam _ _ b _ => betaNormalize fuel (b.instantiate1 arg')
      | _ => .app fn' arg'
    | .lam n t b bi => .lam n (betaNormalize fuel t) (betaNormalize fuel b) bi
    | .forallE n t b bi => .forallE n (betaNormalize fuel t) (betaNormalize fuel b) bi
    | .letE _ _ v b _ => betaNormalize fuel (b.instantiate1 v)
    | .proj s i inner => .proj s i (betaNormalize fuel inner)
    | other => other

private def isDirectNegPair (a b : Expr) : Bool :=
  let fnA := a.getAppFn.consumeMData
  let argsA := a.getAppArgs
  if fnA.constName? == some ``Not && argsA.size == 1 && argsA[0]!.consumeMData == b then
    true
  else
    match a with
    | .forallE _ dom body _ =>
      !body.hasLooseBVar 0 && body.consumeMData.constName? == some ``False && dom.consumeMData == b
    | _ =>
      let fnB := b.getAppFn.consumeMData
      let argsB := b.getAppArgs
      if fnA.constName? == some ``Ne && fnB.constName? == some ``Eq && argsA.size == 3 && argsB.size == 3 then
        (argsA[1]! == argsB[1]! && argsA[2]! == argsB[2]!)
          || (argsA[1]! == argsB[2]! && argsA[2]! == argsB[1]!)
      else
        false

private def isNegationOf (a0 b0 : Expr) : Bool :=
  let a := betaNormalize 32 a0
  let b := betaNormalize 32 b0
  isDirectNegPair a b || isDirectNegPair b a

private def collectConjuncts : Nat → Expr → Array Expr
  | 0, e => #[betaNormalize 32 e]
  | fuel + 1, e0 =>
    let e := betaNormalize 32 e0
    let fn := e.getAppFn.consumeMData
    let args := e.getAppArgs
    if fn.constName? == some ``And && args.size == 2 then
      #[e] ++ collectConjuncts fuel args[0]! ++ collectConjuncts fuel args[1]!
    else
      #[e]

private def collectTopLeafConjuncts : Nat → Expr → Array Expr
  | 0, e => #[betaNormalize 32 e]
  | fuel + 1, e0 =>
    let e := betaNormalize 32 e0
    let fn := e.getAppFn.consumeMData
    let args := e.getAppArgs
    if fn.constName? == some ``And && args.size == 2 then
      collectTopLeafConjuncts fuel args[0]! ++ collectTopLeafConjuncts fuel args[1]!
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
  | fuel + 1, e0 =>
    let e := betaNormalize 32 e0
    match e with
    | .forallE _ dom body _ =>
      isDefinitelyFalseExpr fuel dom || isTrivialTrueExpr fuel body
    | _ =>
      let fn := e.getAppFn.consumeMData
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
      else if fn.constName? == some ``Exists && args.size == 2 then
        false
      else if (fn.constName? == some ``id || fn.constName? == some ``Id) && args.size >= 2 then
        isTrivialTrueExpr fuel args[args.size - 1]!
      else
        false

private def isDefinitelyFalseExpr : Nat → Expr → Bool
  | 0, _ => false
  | fuel + 1, e0 =>
    let e := betaNormalize 32 e0
    match e with
    | .forallE _ dom body _ =>
      isTrivialTrueExpr fuel dom && isDefinitelyFalseExpr fuel body
    | _ =>
      let fn := e.getAppFn.consumeMData
      let args := e.getAppArgs
      if fn.constName? == some ``False || fn.constName? == some ``Empty || fn.constName? == some ``PEmpty then
        true
      else if fn.constName? == some ``Not && args.size == 1 then
        isTrivialTrueExpr fuel args[0]!
      else if fn.constName? == some ``Ne && args.size == 3 then
        args[1]! == args[2]!
      else if fn.constName? == some ``And && args.size == 2 then
        isDefinitelyFalseExpr fuel args[0]!
          || isDefinitelyFalseExpr fuel args[1]!
          || hasComplementaryPair (collectConjuncts fuel e)
      else if fn.constName? == some ``Or && args.size == 2 then
        isDefinitelyFalseExpr fuel args[0]! && isDefinitelyFalseExpr fuel args[1]!
      else if fn.constName? == some ``Iff && args.size == 2 then
        (isTrivialTrueExpr fuel args[0]! && isDefinitelyFalseExpr fuel args[1]!)
          || (isDefinitelyFalseExpr fuel args[0]! && isTrivialTrueExpr fuel args[1]!)
      else if (fn.constName? == some ``Exists || fn.constName? == some ``Subtype) && args.size == 2 then
        if isDefinitelyFalseExpr fuel args[0]! then
          true
        else
          match args[1]!.consumeMData with
          | .lam _ dom body _ =>
            isDefinitelyFalseExpr fuel dom || isDefinitelyFalseExpr fuel body
          | pred =>
            let applied := betaNormalize 32 (.app (pred.liftLooseBVars 0 1) (.bvar 0))
            isDefinitelyFalseExpr fuel applied
      else if (fn.constName? == some ``id || fn.constName? == some ``Id) && args.size >= 2 then
        isDefinitelyFalseExpr fuel args[args.size - 1]!
      else
        false
end

private def hasFalseHypothesisAux (seenHyps : Array Expr) : Expr → Bool
  | .mdata _ inner => hasFalseHypothesisAux seenHyps inner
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
  | .mdata _ inner => isTrivialTrueConclusionAux seenHyps inner
  | .forallE _ dom body _ =>
    let merged := seenHyps ++ collectConjuncts 32 dom
    let lifted := merged.map (fun h => h.liftLooseBVars 0 1)
    isTrivialTrueConclusionAux lifted body
  | e =>
    let en := betaNormalize 32 e
    let leaves := collectTopLeafConjuncts 32 en
    isTrivialTrueExpr 32 en
      || leaves.any (fun c => isTrivialTrueExpr 32 c)
      || leaves.all (fun c => isTrivialTrueExpr 32 c || seenHyps.any (fun h => betaNormalize 32 h == c))
      || seenHyps.any (fun h => betaNormalize 32 h == en)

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
    || s == "congr_simp"

private def hasInternalAuxPart : Name → Bool
  | .anonymous => false
  | .num parent _ => hasInternalAuxPart parent
  | .str parent s => isInternalAuxComponent s || hasInternalAuxPart parent

private def isCompilerAuxConst (env : Environment) (cname : Name) (val : Expr) : Bool :=
  let isProjOrNoUserRange :=
    env.isProjectionFn cname || (declRangeExt.find? (level := .server) env cname).isNone
  isProjOrNoUserRange && (
    hasInternalAuxPart cname
      || isAllowedAuxImplementedBy env cname
      || isAllowedAuxUnsafe env cname
      || isKernelStructProj env cname val
      || isInductiveCompilerAuxName env cname
      || isAuxRecursor env cname
      || isNoConfusion env cname
      || Meta.isMatcherCore env cname
  )

private def sameStringSet (a : Array String) (b : Array String) : Bool :=
  let da := dedupStrings a
  let db := dedupStrings b
  da.size == db.size && da.all (fun x => db.contains x) && db.all (fun x => da.contains x)

private def isArithCarrierBase (base s : String) : Bool :=
  s == base || s.startsWith (base ++ ".")

private def isArithCarrierName (s : String) : Bool :=
  isArithCarrierBase "Int" s
    || isArithCarrierBase "Nat" s
    || isArithCarrierBase "Bool" s
    || isArithCarrierBase "Fin" s
    || isArithCarrierBase "UInt8" s
    || isArithCarrierBase "UInt16" s
    || isArithCarrierBase "UInt32" s
    || isArithCarrierBase "UInt64" s
    || isArithCarrierBase "USize" s
    || isArithCarrierBase "Int8" s
    || isArithCarrierBase "Int16" s
    || isArithCarrierBase "Int32" s
    || isArithCarrierBase "Int64" s
    || isArithCarrierBase "ISize" s
    || isArithCarrierBase "Float" s
    || isArithCarrierBase "Float32" s
    || isArithCarrierBase "BitVec" s
    || isArithCarrierBase "String" s
    || isArithCarrierBase "Char" s
    || isArithCarrierBase "ByteArray" s
    || isArithCarrierBase "Array" s
    || s == "List.length"

private partial def collectExprLiterals (acc : Array String) : Expr → Array String
  | .lit (.natVal _) => if acc.contains "Nat" then acc else acc.push "Nat"
  | .lit (.strVal _) => if acc.contains "String" then acc else acc.push "String"
  | .app fn arg => collectExprLiterals (collectExprLiterals acc fn) arg
  | .lam _ t b _ => collectExprLiterals (collectExprLiterals acc t) b
  | .forallE _ t b _ => collectExprLiterals (collectExprLiterals acc t) b
  | .letE _ t v b _ => collectExprLiterals (collectExprLiterals (collectExprLiterals acc t) v) b
  | .mdata _ inner => collectExprLiterals acc inner
  | .proj _ _ inner => collectExprLiterals acc inner
  | _ => acc

private def isSameModuleConst (env : Environment) (modIdx : Nat) (n : Name) : Bool :=
  match env.getModuleIdxFor? n with
  | some mIdx => mIdx.toNat == modIdx
  | none => true

private def isNonStdModuleConst (env : Environment) (modIdx : Nat) (n : Name) : Bool :=
  match env.getModuleIdxFor? n with
  | none => true
  | some mIdx =>
    if mIdx.toNat == modIdx then
      true
    else
      let mname := env.header.moduleNames[mIdx.toNat]!.toString
      !(mname == "Init" || mname.startsWith "Init." || mname == "Std" || mname.startsWith "Std.")

private partial def evalSmallNatExpr? (env : Environment) (modIdx : Nat) :
    Nat → NameSet → Expr → Option Nat
  | 0, _, _ => none
  | fuel + 1, vis, e0 =>
    let e := e0.consumeMData
    match e with
    | .lit (.natVal k) => some k
    | _ =>
      let fn := e.getAppFn.consumeMData
      let args := e.getAppArgs
      let isNatArg (idx : Nat) : Bool :=
        args[idx]!.consumeMData.constName? == some ``Nat
      let evalBin? (lhs rhs : Expr) (op : Nat → Nat → Option Nat) : Option Nat :=
        match evalSmallNatExpr? env modIdx fuel vis lhs, evalSmallNatExpr? env modIdx fuel vis rhs with
        | some a, some b => op a b
        | _, _ => none
      let safeAdd (a b : Nat) : Option Nat :=
        if a <= 1000000000 && b <= 1000000000 then some (a + b) else none
      let safeSub (a b : Nat) : Option Nat :=
        if a <= 1000000000 && b <= 1000000000 then some (a - b) else none
      let safeMul (a b : Nat) : Option Nat :=
        if a == 0 || b == 0 then some 0
        else if a <= 1000000000 && b <= 1000000000 then some (a * b)
        else none
      if fn.constName? == some ``Nat.zero && args.isEmpty then
        some 0
      else if fn.constName? == some ``Nat.succ && args.size == 1 then
        (evalSmallNatExpr? env modIdx fuel vis args[0]!).map (· + 1)
      else if fn.constName? == some ``Nat.pred && args.size == 1 then
        (evalSmallNatExpr? env modIdx fuel vis args[0]!).map (· - 1)
      else if fn.constName? == some ``OfNat.ofNat && args.size >= 2 then
        evalSmallNatExpr? env modIdx fuel vis args[1]!
      else if fn.constName? == some ``Nat.add && args.size == 2 then
        evalBin? args[0]! args[1]! safeAdd
      else if fn.constName? == some ``Add.add && args.size == 4 && isNatArg 0 then
        evalBin? args[2]! args[3]! safeAdd
      else if fn.constName? == some ``HAdd.hAdd && args.size == 6 && isNatArg 0 && isNatArg 1 && isNatArg 2 then
        evalBin? args[4]! args[5]! safeAdd
      else if fn.constName? == some ``Nat.sub && args.size == 2 then
        evalBin? args[0]! args[1]! safeSub
      else if fn.constName? == some ``Sub.sub && args.size == 4 && isNatArg 0 then
        evalBin? args[2]! args[3]! safeSub
      else if fn.constName? == some ``HSub.hSub && args.size == 6 && isNatArg 0 && isNatArg 1 && isNatArg 2 then
        evalBin? args[4]! args[5]! safeSub
      else if fn.constName? == some ``Nat.mul && args.size == 2 then
        evalBin? args[0]! args[1]! safeMul
      else if fn.constName? == some ``Mul.mul && args.size == 4 && isNatArg 0 then
        evalBin? args[2]! args[3]! safeMul
      else if fn.constName? == some ``HMul.hMul && args.size == 6 && isNatArg 0 && isNatArg 1 && isNatArg 2 then
        evalBin? args[4]! args[5]! safeMul
      else
        match fn with
        | .const cName _ =>
          if args.isEmpty && isNonStdModuleConst env modIdx cName && !vis.contains cName then
            match env.find? cName with
            | some (.defnInfo d) =>
              if d.type.consumeMData.constName? == some ``Nat then
                evalSmallNatExpr? env modIdx fuel (vis.insert cName) d.value
              else
                none
            | _ => none
          else
            none
        | _ => none

private partial def unfoldNonStdTypeAliases (env : Environment) (modIdx : Nat) :
    Nat → NameSet → Expr → Expr
  | 0, _, e => e.consumeMData
  | fuel + 1, unfolded, e0 =>
    let e := e0.consumeMData
    let fn := e.getAppFn.consumeMData
    let args := e.getAppArgs.map (unfoldNonStdTypeAliases env modIdx fuel unfolded)
    match fn with
    | .const cName lvls =>
      if isNonStdModuleConst env modIdx cName
          && !env.isProjectionFn cName
          && !unfolded.contains cName then
        match env.find? cName with
        | some (.defnInfo d) =>
          if !isCompilerAuxConst env cName d.value && (stripForallCodomain d.type).consumeMData.isSort then
            let instVal := d.value.instantiateLevelParams d.levelParams lvls
            let expanded := betaNormalize 64 (mkAppN instVal args)
            unfoldNonStdTypeAliases env modIdx fuel (unfolded.insert cName) expanded
          else
            mkAppN fn args
        | _ => mkAppN fn args
      else
        mkAppN fn args
    | .lam n t b bi =>
      mkAppN (.lam n (unfoldNonStdTypeAliases env modIdx fuel unfolded t)
                     (unfoldNonStdTypeAliases env modIdx fuel unfolded b) bi) args
    | .forallE n t b bi =>
      mkAppN (.forallE n (unfoldNonStdTypeAliases env modIdx fuel unfolded t)
                         (unfoldNonStdTypeAliases env modIdx fuel unfolded b) bi) args
    | .letE _ _ v b _ =>
      let inst := betaNormalize 64 (b.instantiate1 v)
      unfoldNonStdTypeAliases env modIdx fuel unfolded (mkAppN inst args)
    | .proj s i inner =>
      mkAppN (.proj s i (unfoldNonStdTypeAliases env modIdx fuel unfolded inner)) args
    | _ => mkAppN fn args

private partial def exprContainsDegenerateCarrier (modIdx : Nat) (indFuel : Nat) (visInd : NameSet) (e0 : Expr) :
    MetaM Bool := do
  let env ← getEnv
  let e := e0.consumeMData
  let head := e.getAppFn.consumeMData
  let args := e.getAppArgs
  let anyArgDegenerate : MetaM Bool := do
    for arg in args do
      if ← exprContainsDegenerateCarrier modIdx indFuel visInd arg then
        return true
    return false
  if head.constName? == some ``Fin && args.size >= 1 then
    match evalSmallNatExpr? env modIdx 32 {} args[0]! with
    | some 0 | some 1 => return true
    | _ => anyArgDegenerate
  else
    match head with
    | .const cName lvls =>
      if cName == ``Empty || cName == ``PEmpty || cName == ``Unit || cName == ``PUnit
          || cName == ``False || cName == ``True then
        return true
      else if ← anyArgDegenerate then
        return true
      else if indFuel > 0 && isNonStdModuleConst env modIdx cName && !visInd.contains cName then
        match env.find? cName with
        | some (.inductInfo ind) =>
          match ind.ctors with
          | [ctorName] =>
            if ind.numIndices > 0 then
              return false
            else
              match env.find? ctorName with
              | some ctorCi =>
                let ctorType :=
                  if lvls.length == ctorCi.levelParams.length then
                    ctorCi.type.instantiateLevelParams ctorCi.levelParams lvls
                  else
                    ctorCi.type
                Meta.forallTelescope ctorType fun xs _ => do
                  if xs.size <= ind.numParams then
                    return true
                  let paramVars := xs[:ind.numParams].toArray
                  let fieldVars := xs[ind.numParams:].toArray
                  let k := Nat.min args.size paramVars.size
                  let subVars := paramVars[:k].toArray
                  let subArgs := args[:k].toArray
                  let mut instFieldTypes : Array Expr := #[]
                  for fv in fieldVars do
                    let rawFType ← Meta.inferType fv
                    let instFType := if k > 0 then rawFType.replaceFVars subVars subArgs else rawFType
                    let isP ← if instFType.hasLooseBVars then pure false else Meta.isProp instFType
                    if isP then
                      return false
                    instFieldTypes := instFieldTypes.push instFType
                  let visNext := visInd.insert cName
                  for ft in instFieldTypes do
                    let ftExp := (unfoldNonStdTypeAliases env modIdx 32 {} ft).consumeMData
                    if !(← exprContainsDegenerateCarrier modIdx (indFuel - 1) visNext ftExp) then
                      return false
                  return true
              | none => return false
          | _ => return false
        | _ => return false
      else
        return false
    | .lam n t b bi =>
      if ← exprContainsDegenerateCarrier modIdx indFuel visInd t then
        return true
      else if ← Meta.withLocalDecl n bi t (fun fv =>
          exprContainsDegenerateCarrier modIdx indFuel visInd (b.instantiate1 fv)) then
        return true
      else
        anyArgDegenerate
    | .forallE n t b bi =>
      if ← exprContainsDegenerateCarrier modIdx indFuel visInd t then
        return true
      else if ← Meta.withLocalDecl n bi t (fun fv =>
          exprContainsDegenerateCarrier modIdx indFuel visInd (b.instantiate1 fv)) then
        return true
      else
        anyArgDegenerate
    | .letE n t v b _ =>
      if ← exprContainsDegenerateCarrier modIdx indFuel visInd t then
        return true
      else if ← exprContainsDegenerateCarrier modIdx indFuel visInd v then
        return true
      else if ← Meta.withLetDecl n t v (fun fv =>
          exprContainsDegenerateCarrier modIdx indFuel visInd (b.instantiate1 fv)) then
        return true
      else
        anyArgDegenerate
    | .proj _ _ inner =>
      if ← exprContainsDegenerateCarrier modIdx indFuel visInd inner then
        return true
      else
        anyArgDegenerate
    | _ =>
      anyArgDegenerate

private def extractStrictNonemptyTarget (env : Environment) (modIdx : Nat) (e0 : Expr) : IO (Option String) := do
  if e0.consumeMData.isForall then
    return none
  else
    let e := (unfoldNonStdTypeAliases env modIdx 64 {} e0).consumeMData
    if e.isForall then
      return none
    else
      let fn := e.getAppFn.consumeMData
      let args := e.getAppArgs
      if fn.constName? == some ``Nonempty && args.size == 1 then
        let inner := args[0]!.consumeMData
        if inner.isForall then
          return none
        else
          let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
          let st : Core.State := { env := env }
          let (isDeg, _) ← (Core.withCurrHeartbeats ((exprContainsDegenerateCarrier modIdx 16 {} inner).run')).toIO ctx st
          if isDeg then
            return none
          else
            match inner.getAppFn.consumeMData.constName? with
            | some targetName =>
              if isForbiddenNonemptyWrapper targetName then return none
              else return some targetName.toString
            | none => return none
      else
        return none

private def collectArithCarriersAux (env : Environment) (modIdx : Nat) :
    Nat → NameSet → Array String → Expr → (NameSet × Array String)
  | 0, visited, acc, _ => (visited, acc)
  | fuel + 1, visited, acc, e =>
    let acc0 := collectExprLiterals acc e
    e.getUsedConstants.foldl (init := (visited, acc0)) fun (vis, out) n =>
      let s := n.toString
      let out1 := if isArithCarrierName s && !out.contains s then out.push s else out
      if isNonStdModuleConst env modIdx n && !vis.contains n then
        let vis1 := vis.insert n
        match env.find? n with
        | some cinfo =>
          let (vis2, out2) := collectArithCarriersAux env modIdx fuel vis1 out1 cinfo.type
          match cinfo with
          | .inductInfo ind =>
            ind.ctors.foldl (init := (vis2, out2)) fun (vi, oi) ctorName =>
              match env.find? ctorName with
              | some ctorCi => collectArithCarriersAux env modIdx fuel vi oi ctorCi.type
              | none => (vi, oi)
          | _ =>
            match cinfo.value? (allowOpaque := true) with
            | some v => collectArithCarriersAux env modIdx fuel vis2 out2 v
            | none => (vis2, out2)
        | none => (vis1, out1)
      else
        (vis, out1)

private def collectArithCarriers (env : Environment) (modIdx : Nat) (e : Expr) : Array String :=
  (collectArithCarriersAux env modIdx 512 {} #[] e).2

private def isCollapsibleLetVal (e0 : Expr) : Bool :=
  let e := e0.consumeMData
  match e with
  | .bvar _ | .fvar _ | .lit _ | .const _ _ | .sort _ | .lam _ _ _ _ | .proj _ _ _ => true
  | _ =>
    let head := e.getAppFn.consumeMData
    head.constName? == some ``And.intro
      || head.constName? == some ``Prod.mk
      || head.constName? == some ``PProd.mk

private partial def normalizeForUsageM : Nat → Expr → StateM (Std.HashMap Expr Expr) Expr
  | 0, e => pure e.consumeMData
  | fuel + 1, e0 => do
    let e := e0.consumeMData
    if let some cached := (← get).get? e then
      return cached
    let res ← match e with
      | .mdata _ inner => normalizeForUsageM fuel inner
      | .lam n t b bi =>
        pure (.lam n (← normalizeForUsageM fuel t) (← normalizeForUsageM fuel b) bi)
      | .forallE n t b bi =>
        pure (.forallE n (← normalizeForUsageM fuel t) (← normalizeForUsageM fuel b) bi)
      | .letE n t v b nondep =>
        let b' ← normalizeForUsageM fuel b
        if !b'.hasLooseBVar 0 then
          normalizeForUsageM fuel (b'.lowerLooseBVars 1 1)
        else
          let v' ← normalizeForUsageM fuel v
          if isCollapsibleLetVal v' then
            normalizeForUsageM fuel (b'.instantiate1 v')
          else
            let t' ← normalizeForUsageM fuel t
            pure (.letE n t' v' b' nondep)
      | .app fn arg =>
        let fn' ← normalizeForUsageM fuel fn
        match fn' with
        | .lam _ _ body _ =>
          if !body.hasLooseBVar 0 then
            normalizeForUsageM fuel (body.lowerLooseBVars 1 1)
          else
            let arg' ← normalizeForUsageM fuel arg
            normalizeForUsageM fuel (body.instantiate1 arg')
        | _ =>
          let arg' ← normalizeForUsageM fuel arg
          let appE := .app fn' arg'
          let head := appE.getAppFn.consumeMData
          let args := appE.getAppArgs
          if (head.constName? == some ``id || head.constName? == some ``Function.const) then
            if head.constName? == some ``id && args.size == 2 then
              pure args[1]!
            else if head.constName? == some ``Function.const && args.size == 4 then
              pure args[2]!
            else
              pure appE
          else if (head.constName? == some ``And.left || head.constName? == some ``Prod.fst) && args.size == 3 then
            let p := args[2]!.consumeMData
            let pFn := p.getAppFn.consumeMData
            let pArgs := p.getAppArgs
            if (pFn.constName? == some ``And.intro || pFn.constName? == some ``Prod.mk) && pArgs.size == 4 then
              normalizeForUsageM fuel pArgs[2]!
            else pure appE
          else if (head.constName? == some ``And.right || head.constName? == some ``Prod.snd) && args.size == 3 then
            let p := args[2]!.consumeMData
            let pFn := p.getAppFn.consumeMData
            let pArgs := p.getAppArgs
            if (pFn.constName? == some ``And.intro || pFn.constName? == some ``Prod.mk) && pArgs.size == 4 then
              normalizeForUsageM fuel pArgs[3]!
            else pure appE
          else
            pure appE
      | .proj typeName idx structE =>
        let s' ← normalizeForUsageM fuel structE
        let sFn := s'.getAppFn.consumeMData
        let sArgs := s'.getAppArgs
        if typeName == ``And && sFn.constName? == some ``And.intro && sArgs.size == 4 then
          if idx == 0 then normalizeForUsageM fuel sArgs[2]!
          else if idx == 1 then normalizeForUsageM fuel sArgs[3]!
          else pure (.proj typeName idx s')
        else if (typeName == ``Prod && sFn.constName? == some ``Prod.mk && sArgs.size == 4)
             || (typeName == ``PProd && sFn.constName? == some ``PProd.mk && sArgs.size == 4) then
          if idx == 0 then normalizeForUsageM fuel sArgs[2]!
          else if idx == 1 then normalizeForUsageM fuel sArgs[3]!
          else pure (.proj typeName idx s')
        else
          pure (.proj typeName idx s')
      | other => pure other
    modify fun m => m.insert e res
    return res

private def normalizeForUsage (fuel : Nat) (e : Expr) : Expr :=
  (normalizeForUsageM fuel e).run' {}

private partial def collectExprStructProjsM (env : Environment) (modIdx : Nat) :
    Nat → Expr → StateM (NameSet × Std.HashSet Expr × Array String) Unit
  | 0, _ => pure ()
  | fuel + 1, e0 => do
    let e := e0.consumeMData
    let (_, exprVis, _) ← get
    if exprVis.contains e then
      return ()
    modify fun (nv, ev, acc) => (nv, ev.insert e, acc)
    match e with
    | .proj sName idx inner =>
      let tag := sName.toString ++ "#" ++ toString idx
      modify fun (nv, ev, acc) => (nv, ev, if acc.contains tag then acc else acc.push tag)
      collectExprStructProjsM env modIdx (fuel + 1) inner
    | .const cName _ =>
      match env.getProjectionFnInfo? cName with
      | some pinfo =>
        let indName := match env.find? pinfo.ctorName with
          | some (.ctorInfo ci) => ci.induct
          | _ => cName.getPrefix
        let tag := indName.toString ++ "#" ++ toString pinfo.i
        modify fun (nv, ev, acc) => (nv, ev, if acc.contains tag then acc else acc.push tag)
      | none => pure ()
      let (nameVis, _, _) ← get
      if isSameModuleConst env modIdx cName
          && !(env.isProjectionFn cName || cName.toString.endsWith "_nonempty")
          && !nameVis.contains cName then
        modify fun (nv, ev, acc) => (nv.insert cName, ev, acc)
        match env.find? cName with
        | some cinfo =>
          collectExprStructProjsM env modIdx fuel (normalizeForUsage 128 cinfo.type)
          match cinfo.value? (allowOpaque := true) with
          | some v => collectExprStructProjsM env modIdx fuel (normalizeForUsage 128 v)
          | none => pure ()
        | none => pure ()
    | .app fn arg =>
      collectExprStructProjsM env modIdx (fuel + 1) fn
      collectExprStructProjsM env modIdx (fuel + 1) arg
    | .lam _ t b _ =>
      collectExprStructProjsM env modIdx (fuel + 1) t
      collectExprStructProjsM env modIdx (fuel + 1) b
    | .forallE _ t b _ =>
      collectExprStructProjsM env modIdx (fuel + 1) t
      collectExprStructProjsM env modIdx (fuel + 1) b
    | .letE _ t v b _ =>
      if b.hasLooseBVar 0 then
        collectExprStructProjsM env modIdx (fuel + 1) t
        collectExprStructProjsM env modIdx (fuel + 1) v
        collectExprStructProjsM env modIdx (fuel + 1) b
      else
        collectExprStructProjsM env modIdx (fuel + 1) b
    | .mdata _ inner =>
      collectExprStructProjsM env modIdx (fuel + 1) inner
    | _ => pure ()

private def collectExprStructProjsRec (env : Environment) (modIdx : Nat)
    (fuel : Nat) (visited : NameSet) (acc : Array String) (e : Expr) : (NameSet × Array String) :=
  let (_, (nv, _, out)) := (collectExprStructProjsM env modIdx fuel e).run (visited, {}, acc)
  (nv, out)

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
      let unrefs ← Core.withCurrHeartbeats ((findUnreferencedPropFieldsMeta ind usedProjTags).run')
      for u in unrefs do
        if !out.contains u then
          out := out.push u
    return out
  let (res, _) ← action.toIO ctx st
  return res

private def collectCaeConstsAux (env : Environment) (modIdx : Nat) :
    Nat → NameSet → Array String → Expr → (NameSet × Array String)
  | 0, visited, acc, _ => (visited, acc)
  | fuel + 1, visited, acc, e =>
    e.getUsedConstants.foldl (init := (visited, acc)) fun (vis, out) n =>
      let s := n.toString
      let out1 := if s.startsWith "CaeAxioms." && !out.contains s then out.push s else out
      if isSameModuleConst env modIdx n && !vis.contains n then
        let vis1 := vis.insert n
        match env.find? n with
        | some cinfo =>
          let (vis2, out2) := collectCaeConstsAux env modIdx fuel vis1 out1 cinfo.type
          match cinfo with
          | .inductInfo ind =>
            ind.ctors.foldl (init := (vis2, out2)) fun (vi, oi) ctorName =>
              match env.find? ctorName with
              | some ctorCi => collectCaeConstsAux env modIdx fuel vi oi ctorCi.type
              | none => (vi, oi)
          | _ =>
            match cinfo.value? (allowOpaque := true) with
            | some v => collectCaeConstsAux env modIdx fuel vis2 out2 v
            | none => (vis2, out2)
        | none => (vis1, out1)
      else
        (vis, out1)

private def collectCaeConsts (env : Environment) (modIdx : Nat) (e : Expr) : Array String :=
  (collectCaeConstsAux env modIdx 512 {} #[] e).2

private partial def unfoldSameModDefsM (env : Environment) (modIdx : Nat) :
    Nat → NameSet → Expr → StateM (Std.HashMap Expr Expr) Expr
  | 0, _, e => pure e.consumeMData
  | fuel + 1, unfolded, e0 => do
    let e := e0.consumeMData
    if unfolded.isEmpty then
      if let some cached := (← get).get? e then
        return cached
    let fn := e.getAppFn.consumeMData
    let mut args : Array Expr := #[]
    for a in e.getAppArgs do
      args := args.push (← unfoldSameModDefsM env modIdx fuel unfolded a)
    let res ← match fn with
      | .const cName lvls =>
        if isSameModuleConst env modIdx cName
            && !env.isProjectionFn cName
            && !unfolded.contains cName then
          match env.find? cName with
          | some (.defnInfo d) =>
            let isUserDef := !hasInternalAuxPart cName && !isCompilerAuxConst env cName d.value
            let isLocalMatcher := Meta.isMatcherCore env cName
            if isUserDef || isLocalMatcher then
              let instVal := d.value.instantiateLevelParams d.levelParams lvls
              let expanded := mkAppN instVal args
              unfoldSameModDefsM env modIdx fuel (unfolded.insert cName) expanded
            else
              pure (mkAppN fn args)
          | some (.thmInfo t) =>
            if (privatePrefix? cName).isSome && !hasInternalAuxPart cName && !isCompilerAuxConst env cName t.value then
              let instVal := t.value.instantiateLevelParams t.levelParams lvls
              let expanded := mkAppN instVal args
              unfoldSameModDefsM env modIdx fuel (unfolded.insert cName) expanded
            else
              pure (mkAppN fn args)
          | _ => pure (mkAppN fn args)
        else
          pure (mkAppN fn args)
      | .lam n t b bi =>
        let fn' := .lam n (← unfoldSameModDefsM env modIdx fuel unfolded t)
                          (← unfoldSameModDefsM env modIdx fuel unfolded b) bi
        pure (mkAppN fn' args)
      | .forallE n t b bi =>
        let fn' := .forallE n (← unfoldSameModDefsM env modIdx fuel unfolded t)
                              (← unfoldSameModDefsM env modIdx fuel unfolded b) bi
        pure (mkAppN fn' args)
      | .letE n t v b nondep =>
        let fn' := .letE n (← unfoldSameModDefsM env modIdx fuel unfolded t)
                           (← unfoldSameModDefsM env modIdx fuel unfolded v)
                           (← unfoldSameModDefsM env modIdx fuel unfolded b) nondep
        pure (mkAppN fn' args)
      | .proj s i inner =>
        pure (mkAppN (.proj s i (← unfoldSameModDefsM env modIdx fuel unfolded inner)) args)
      | _ => pure (mkAppN fn args)
    if unfolded.isEmpty then
      modify fun m => m.insert e res
    return res

private def unfoldSameModDefsForUsage (env : Environment) (modIdx : Nat)
    (fuel : Nat) (unfolded : NameSet) (e : Expr) : Expr :=
  (unfoldSameModDefsM env modIdx fuel unfolded e).run' {}

private partial def exprUsesFVarLiveM (fv : FVarId) (e0 : Expr) : StateM (Std.HashMap Expr Bool) Bool := do
  let e := e0.consumeMData
  if !e.hasFVar then
    return false
  if let some cached := (← get).get? e then
    return cached
  let res ← match e with
    | .fvar id => pure (id == fv)
    | .app fn arg =>
      if ← exprUsesFVarLiveM fv fn then pure true
      else exprUsesFVarLiveM fv arg
    | .lam _ t b _ =>
      if ← exprUsesFVarLiveM fv t then pure true
      else exprUsesFVarLiveM fv b
    | .forallE _ t b _ =>
      if ← exprUsesFVarLiveM fv t then pure true
      else exprUsesFVarLiveM fv b
    | .letE _ t v b _ =>
      let inBind ← if b.hasLooseBVar 0 then
          if ← exprUsesFVarLiveM fv t then pure true
          else exprUsesFVarLiveM fv v
        else pure false
      if inBind then pure true
      else exprUsesFVarLiveM fv b
    | .proj _ _ inner => exprUsesFVarLiveM fv inner
    | _ => pure false
  modify fun m => m.insert e res
  return res

private def exprUsesFVarLive (fv : FVarId) (e : Expr) : Bool :=
  (exprUsesFVarLiveM fv e).run' {}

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
      let deadFs ← Core.withCurrHeartbeats ((findDeadStructFieldsMeta ind).run')
      for df in deadFs do
        if !out.contains df then
          out := out.push df
    return out
  let (res, _) ← action.toIO ctx st
  return res

private partial def isUserStructDomMeta (dom : Expr) : MetaM Bool := do
  let env ← getEnv
  let domW ← Meta.whnf dom
  let head := domW.getAppFn.consumeMData
  let args := domW.getAppArgs
  if (head.constName? == some ``Prod || head.constName? == some ``PProd) && args.size == 2 then
    let leftS ← isUserStructDomMeta args[0]!
    if leftS then
      return true
    else
      isUserStructDomMeta args[1]!
  else
    match head.constName? with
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

private def checkUnusedPremiseEtaZeta (modIdx : Nat) (thmType : Expr) (thmVal : Expr) : MetaM Bool := do
  let env ← getEnv
  Meta.forallTelescopeReducing thmType fun xs _ => do
    if xs.isEmpty then
      return false
    let mut checkIdxs : Array Nat := #[]
    for i in [:xs.size] do
      let fv := xs[i]!
      let dom ← Meta.inferType fv
      let isP ← Meta.isProp dom
      let isS ← if isP then pure false else isUserStructDomMeta dom
      if isP || isS then
        checkIdxs := checkIdxs.push i
    if checkIdxs.isEmpty then
      return false
    let applied0 := normalizeForUsage 256 (mkAppN thmVal xs)
    let pass1 := normalizeForUsage 256 (unfoldSameModDefsForUsage env modIdx 64 {} applied0)
    let normBody := normalizeForUsage 256 (unfoldSameModDefsForUsage env modIdx 64 {} pass1)
    let mut live : Array Bool := #[]
    for k in [:xs.size] do
      live := live.push (exprUsesFVarLive xs[k]!.fvarId! normBody)
    let mut revIdx := xs.size
    while revIdx > 0 do
      revIdx := revIdx - 1
      if live[revIdx]! then
        let laterDom ← Meta.inferType xs[revIdx]!
        let normDom := normalizeForUsage 64 laterDom
        for i in [:revIdx] do
          if !live[i]! && exprUsesFVarLive xs[i]!.fvarId! normDom then
            live := live.set! i true
    for i in checkIdxs do
      if !live[i]! then
        return true
    return false

private def findUnusedPremisesBatch (env : Environment) (modIdx : Nat) (thms : Array (String × Expr × Expr)) : IO (Array String) := do
  let ctx : Core.Context := { fileName := "<kernel-audit>", fileMap := default }
  let st : Core.State := { env := env }
  let action : CoreM (Array String) := do
    let mut out : Array String := #[]
    for (cnameStr, thmType, thmVal) in thms do
      let bad ← Core.withCurrHeartbeats ((checkUnusedPremiseEtaZeta modIdx thmType thmVal).run')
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
      let axs ← Core.withCurrHeartbeats (Lean.collectAxioms cname)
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
    let mut publicThmVals : Array (String × Expr × Expr) := #[]
    let mut unusedPremiseDecls : Array String := #[]
    let mut declUsedConsts : Array (String × Array String) := #[]
    let mut declUsedArith : Array (String × Array String) := #[]
    let mut projVisited : NameSet := {}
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
            let usedInInd := ind.ctors.foldl (init := collectCaeConsts env idx ind.type) fun acc ctorName =>
              match env.find? ctorName with
              | some ctorCi => dedupStrings (acc ++ collectCaeConsts env idx ctorCi.type)
              | none => acc
            declUsedConsts := declUsedConsts.push (cnameStr, usedInInd)
            let arithInInd := ind.ctors.foldl (init := collectArithCarriers env idx ind.type) fun acc ctorName =>
              match env.find? ctorName with
              | some ctorCi => dedupStrings (acc ++ collectArithCarriers env idx ctorCi.type)
              | none => acc
            if !arithInInd.isEmpty then
              declUsedArith := declUsedArith.push (cnameStr, arithInInd)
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
              let used := dedupStrings (collectCaeConsts env idx d.type ++ collectCaeConsts env idx d.value)
              declUsedConsts := declUsedConsts.push (cnameStr, used)
              let arith := dedupStrings (collectArithCarriers env idx d.type ++ collectArithCarriers env idx d.value)
              if !arith.isEmpty then
                declUsedArith := declUsedArith.push (cnameStr, arith)
        | .thmInfo t =>
          if !isCompilerAuxConst env cname t.value then
            if hasNonDefaultBinderInForallSpine cinfo.type then
              if !implicitBinderDecls.contains cnameStr then
                implicitBinderDecls := implicitBinderDecls.push cnameStr
            if !isModulePrivate modName cname then
              let nonemptyTgt ← extractStrictNonemptyTarget env idx cinfo.type
              let isNonemptyWitness := nonemptyTgt.isSome
              if let some tgt := nonemptyTgt then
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
                publicThmVals := publicThmVals.push (cnameStr, cinfo.type, t.value)
              let used := dedupStrings (collectCaeConsts env idx t.type ++ collectCaeConsts env idx t.value)
              declUsedConsts := declUsedConsts.push (cnameStr, used)
              let arith := dedupStrings (collectArithCarriers env idx t.type ++ collectArithCarriers env idx t.value)
              if !arith.isEmpty then
                declUsedArith := declUsedArith.push (cnameStr, arith)
              if !isNonemptyWitness then
                let (pv1, ut1) := collectExprStructProjsRec env idx 512 projVisited usedProjTags (normalizeForUsage 256 t.type)
                let (pv2, ut2) := collectExprStructProjsRec env idx 512 pv1 ut1 (normalizeForUsage 256 t.value)
                projVisited := pv2
                usedProjTags := ut2
        | _ => pure ()

    deadStructFields ← findDeadStructFieldsBatch env userInducts
    unreferencedPropFields ← findUnreferencedPropFieldsBatch env userInducts usedProjTags
    unusedPremiseDecls ← findUnusedPremisesBatch env idx publicThmVals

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
      && unreferencedPropFields.isEmpty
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
