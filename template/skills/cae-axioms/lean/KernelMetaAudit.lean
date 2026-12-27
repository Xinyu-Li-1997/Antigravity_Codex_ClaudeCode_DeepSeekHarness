import Lean

open Lean Elab Meta

namespace KernelMetaAudit

def allowedAxioms : List Name := [`propext, `Classical.choice, `Quot.sound]

def forbiddenCompilerAxioms : List Name := [`Lean.ofReduceBool, `Lean.trustCompiler]

def reservedSlotShorts : List String :=
  [ "inconsistent", "consistent", "proved", "refuted", "model_pos", "model_neg"
  , "delta", "cond_proof", "delta_nec", "delta_t2", "delta_t3" ]

def isDeltaT1SlotName (s : String) : Option Nat :=
  if s.startsWith "delta_t1_" then
    let tail := (s.drop 9).toString
    if !tail.isEmpty && tail.all Char.isDigit then tail.toNat? else none
  else none

def isReservedClaimShort (s : String) : Bool :=
  reservedSlotShorts.contains s || (isDeltaT1SlotName s).isSome

def readLeanSource (p : String) : IO String := do
  return ((← IO.FS.readFile p).replace "\r\n" "\n").replace "\r" "\n"

def extractRawSlice (src : String) (stx : Syntax) : String :=
  match stx.getPos?, stx.getTailPos? with
  | some b, some e => (String.Pos.Raw.extract src b e).trimAscii.toString
  | _, _ => ""

partial def scanSyntaxTree (stx : Syntax) : Option String :=
  match stx with
  | .missing => none
  | .atom _ val =>
    if val == "#eval" || val == "#eval!" || val == "#check" || val == "#print" || val == "#reduce" then
      some "FORBIDDEN_COMMAND_EVAL"
    else if val == "macro" || val == "macro_rules" || val == "syntax" || val == "notation"
         || val == "infix" || val == "infixl" || val == "infixr" || val == "prefix"
         || val == "postfix" || val == "elab" || val == "elab_rules" then
      some "FORBIDDEN_COMMAND_MACRO"
    else if val == "run_cmd" || val == "run_tac" || val == "by_elab" then
      some "FORBIDDEN_METAPROGRAMMING"
    else if val == "set_option" then some "FORBIDDEN_TERM_SET_OPTION"
    else if val == "@[" || val == "unsafe" || val == "partial" then some "FORBIDDEN_DECL_ATTRIBUTE"
    else if val == "axiom" || val == "opaque" then some "FORBIDDEN_EXTRA_AXIOM"
    else none
  | .ident _ rawVal id _ =>
    let s := rawVal.toString; let n := id.toString
    if s == "run_cmd" || s == "run_tac" || s == "by_elab"
       || n == "run_cmd" || n == "run_tac" || n == "by_elab" then
      some "FORBIDDEN_METAPROGRAMMING"
    else none
  | .node _ kind args =>
    if kind == `Lean.Parser.Command.eval || kind == `Lean.Parser.Command.check
       || kind == `Lean.Parser.Command.print || kind == `Lean.Parser.Command.printAxioms
       || kind == `Lean.Parser.Command.printEqns || kind == `Lean.Parser.Command.reduce then
      some "FORBIDDEN_COMMAND_EVAL"
    else if kind == `Lean.Parser.Command.macro || kind == `Lean.Parser.Command.macro_rules
         || kind == `Lean.Parser.Command.syntax || kind == `Lean.Parser.Command.syntaxAbbrev
         || kind == `Lean.Parser.Command.notation || kind == `Lean.Parser.Command.mixfix
         || kind == `Lean.Parser.Command.elab || kind == `Lean.Parser.Command.elab_rules then
      some "FORBIDDEN_COMMAND_MACRO"
    else if kind == `Lean.Parser.Command.set_option || kind == `Lean.Parser.Term.set_option then
      some "FORBIDDEN_TERM_SET_OPTION"
    else if kind == `Lean.Parser.Term.attributes || kind == `Lean.Parser.Term.attrInstance
         || kind == `Lean.Parser.Command.attribute || kind == `Lean.Parser.Command.unsafe
         || kind == `Lean.Parser.Command.partial then
      some "FORBIDDEN_DECL_ATTRIBUTE"
    else if kind == `Lean.Parser.Command.axiom || kind == `Lean.Parser.Command.opaque then
      some "FORBIDDEN_EXTRA_AXIOM"
    else if kind == `Lean.Parser.Command.inductive || kind == `Lean.Parser.Command.classInductive then
      some "FORBIDDEN_CUSTOM_INDUCTIVE"
    else if kind == `Lean.Parser.Command.openRenaming then
      some "FORBIDDEN_OPEN_RENAMING"
    else args.findSome? scanSyntaxTree

def classifyTokenAtError (ictx : Parser.InputContext) (env : Environment) (pos : Position) : Option String :=
  let bytePos := ictx.fileMap.ofPosition pos
  let pmctx : Parser.ParserModuleContext := { env := env, options := {} }
  let ps0 : Parser.ParserState := { pos := bytePos, cache := Parser.initCacheForInput ictx.inputString }
  let ps1 := Parser.whitespace.run ictx pmctx (Parser.getTokenTable env) ps0
  if ictx.atEnd ps1.pos then none
  else
    let ps2 := (Parser.tokenFn []).run ictx pmctx (Parser.getTokenTable env) ps1
    if ps2.stxStack.isEmpty then none else scanSyntaxTree ps2.stxStack.back

structure ScanResult where
  ok : Bool
  rejectionCode : Option String := none
  detail : String := ""
  echoCtx : String := ""
  echoGamma : String := ""
  echoPhi : String := ""
  echoDelta : String := ""

def checkHeaderImports (hdr : TSyntax `Lean.Parser.Module.header) (isAxioms : Bool) : Except String Unit := do
  let raw := hdr.raw
  if !raw[0].getArgs.isEmpty || !raw[1].getArgs.isEmpty then throw "FORBIDDEN_IMPORT"
  let impNodes := raw[2].getArgs
  if impNodes.isEmpty then throw "FORBIDDEN_IMPORT"
  let mut mods : Array Name := #[]
  for imp in impNodes do
    if imp.getKind != `Lean.Parser.Module.import then throw "FORBIDDEN_IMPORT"
    if !imp[0].getArgs.isEmpty || !imp[1].getArgs.isEmpty || !imp[3].getArgs.isEmpty then throw "FORBIDDEN_IMPORT"
    mods := mods.push imp[4].getId
  if isAxioms then
    if mods != #[`Init] then throw "FORBIDDEN_IMPORT"
  else
    for m in mods do
      if m != `Init && m != `ProjectAxioms then throw "FORBIDDEN_IMPORT"
    if !mods.contains `ProjectAxioms then throw "FORBIDDEN_IMPORT"

def getDeclShortName (innerDecl : Syntax) : Name :=
  let declId := innerDecl[1]
  if declId.getKind == `Lean.Parser.Command.declId then declId[0].getId
  else if declId.isIdent then declId.getId
  else Name.anonymous

def resolveScopedDeclName (curNs declId : Name) : Name :=
  match declId.components with
  | `_root_ :: rest => rest.foldl (fun acc n => acc ++ n) Name.anonymous
  | _ => if curNs.isAnonymous then declId else curNs ++ declId

def scanSourceFile (initEnv : Environment) (src fileName : String) (isAxioms : Bool) (targetName : String) : IO ScanResult := do
  let ictx := Parser.mkInputContext src fileName
  let (hdr, hstate, hmsgs) ← Parser.parseHeader ictx
  if hmsgs.hasErrors then return { ok := false, rejectionCode := some "PARSE_ERROR", detail := "header parse error" }
  if let .error code := checkHeaderImports hdr isAxioms then
    return { ok := false, rejectionCode := some code, detail := "forbidden header import" }
  let pmctx : Parser.ParserModuleContext := { env := initEnv, options := {} }
  let mut s := hstate; let mut m := hmsgs; let mut cmds : Array Syntax := #[]
  let mut reachedEoi := false
  for _ in [0:4097] do
    let prevPos := s.pos
    let (cmd, s2, m2) := Parser.parseCommand ictx pmctx s m
    cmds := cmds.push cmd; s := s2; m := m2
    if Parser.isTerminalCommand cmd then
      reachedEoi := true
      break
    if s.pos <= prevPos then break

  for cmd in cmds do
    if let some code := scanSyntaxTree cmd then
      return { ok := false, rejectionCode := some code, detail := s!"forbidden syntax in {fileName}" }
  for msg in m.toList do
    if msg.severity == .error then
      if let some code := classifyTokenAtError ictx initEnv msg.pos then
        return { ok := false, rejectionCode := some code, detail := "forbidden construct at parse error" }
  if !reachedEoi || !ictx.atEnd s.pos then
    if cmds.size >= 4097 && !reachedEoi then
      return { ok := false, rejectionCode := some "COMMAND_BUDGET_EXCEEDED", detail := s!"command budget (4096) exceeded in {fileName}" }
    let mut errs : Array String := #[]
    for msg in m.toList do
      if msg.severity == .error then errs := errs.push (← msg.data.toString)
    let errDetail := if errs.isEmpty then s!"unconsumed trailing input in {fileName}" else String.intercalate "; " errs.toList
    return { ok := false, rejectionCode := some "PARSE_ERROR", detail := errDetail }

  let tgtSimple := Name.mkSimple targetName
  let mut sawCtx := false; let mut echoCtx := ""; let mut echoGamma := ""; let mut echoPhi := ""; let mut echoDelta := ""
  let mut scopeStack : Array (Bool × Name) := #[]
  for cmd in cmds do
    let k := cmd.getKind
    if k == `Lean.Parser.Command.eoi || k == `Lean.Parser.Command.moduleDoc || k == `Lean.Parser.Command.open then
      pure ()
    else if k == `Lean.Parser.Command.namespace then
      let segs := cmd[1].getId.components
      if segs.isEmpty then
        return { ok := false, rejectionCode := some "PARSE_ERROR", detail := s!"invalid namespace in {fileName}" }
      for seg in segs do
        scopeStack := scopeStack.push (true, seg)
    else if k == `Lean.Parser.Command.section then
      if (cmd[0].getArgs.toList.drop 1).any (fun a => !a.getArgs.isEmpty) then
        return { ok := false, rejectionCode := some "FORBIDDEN_DECL_ATTRIBUTE", detail := "forbidden section modifier" }
      if cmd[2].getArgs.isEmpty then
        scopeStack := scopeStack.push (false, Name.anonymous)
      else
        let segs := cmd[2][0].getId.components
        if segs.isEmpty then
          return { ok := false, rejectionCode := some "PARSE_ERROR", detail := s!"invalid section in {fileName}" }
        for seg in segs do
          scopeStack := scopeStack.push (false, seg)
    else if k == `Lean.Parser.Command.end then
      if cmd[1].getArgs.isEmpty then
        if scopeStack.isEmpty || !scopeStack.back!.2.isAnonymous then
          return { ok := false, rejectionCode := some "PARSE_ERROR", detail := s!"mismatched anonymous end in {fileName}" }
        scopeStack := scopeStack.pop
      else
        let segs := cmd[1][0].getId.components
        if segs.isEmpty then
          return { ok := false, rejectionCode := some "PARSE_ERROR", detail := s!"invalid end in {fileName}" }
        for seg in segs.reverse do
          if scopeStack.isEmpty || scopeStack.back!.2 != seg then
            return { ok := false, rejectionCode := some "PARSE_ERROR", detail := s!"mismatched end {seg} in {fileName}" }
          scopeStack := scopeStack.pop
    else if k == `Lean.Parser.Command.declaration then
      let mods := cmd[0]
      if (mods.getArgs.toList.drop 1).any (fun a => !a.getArgs.isEmpty) then
        return { ok := false, rejectionCode := some "FORBIDDEN_DECL_ATTRIBUTE", detail := "forbidden modifier" }
      let curNs := scopeStack.foldl (fun acc (isNs, nm) => if isNs && !nm.isAnonymous then acc ++ nm else acc) Name.anonymous
      let inner := cmd[1]; let ik := inner.getKind
      let fullDecl := resolveScopedDeclName curNs (getDeclShortName inner)
      if isAxioms then
        if ik == `Lean.Parser.Command.structure then
          if inner[0].getKind == `Lean.Parser.Command.classTk then
            return { ok := false, rejectionCode := some "FORBIDDEN_CUSTOM_INDUCTIVE", detail := "class forbidden" }
          if fullDecl != `Ctx || sawCtx then
            return { ok := false, rejectionCode := some "FORBIDDEN_CUSTOM_INDUCTIVE", detail := "only unique Ctx allowed" }
          if !inner[3].getArgs.isEmpty || !inner[5][0].getArgs.isEmpty then
            return { ok := false, rejectionCode := some "FORBIDDEN_CTX_TYPE", detail := "Ctx extends/deriving forbidden" }
          sawCtx := true; echoCtx := extractRawSlice src cmd
        else if ik == `Lean.Parser.Command.definition then
          if (fullDecl == `Gamma || fullDecl == `Γ) && echoGamma.isEmpty then echoGamma := extractRawSlice src cmd
          if fullDecl == tgtSimple && echoPhi.isEmpty then echoPhi := extractRawSlice src cmd
        else return { ok := false, rejectionCode := some "FORBIDDEN_SYNTAX", detail := s!"disallowed {ik}" }
      else
        if ik == `Lean.Parser.Command.structure then
          return { ok := false, rejectionCode := some "FORBIDDEN_CUSTOM_INDUCTIVE", detail := "structure forbidden in Claim" }
        else if ik == `Lean.Parser.Command.definition then
          if fullDecl == `Claim.delta && echoDelta.isEmpty then echoDelta := extractRawSlice src cmd
        else if ik == `Lean.Parser.Command.theorem then pure ()
        else return { ok := false, rejectionCode := some "FORBIDDEN_SYNTAX", detail := s!"disallowed {ik}" }
    else return { ok := false, rejectionCode := some "FORBIDDEN_SYNTAX", detail := s!"disallowed command {k}" }

  if m.hasErrors then
    let mut errs : Array String := #[]
    for msg in m.toList do
      if msg.severity == .error then errs := errs.push (← msg.data.toString)
    return { ok := false, rejectionCode := some "PARSE_ERROR", detail := String.intercalate "; " errs.toList }
  return { ok := true, echoCtx := echoCtx, echoGamma := echoGamma, echoPhi := echoPhi, echoDelta := echoDelta }

def mkAndRight : List Expr → Expr
  | [] => mkConst ``True []
  | [c] => c
  | c :: cs => mkApp2 (mkConst ``And []) c (mkAndRight cs)

partial def flattenAnd (e : Expr) : List Expr :=
  if e.isAppOfArity ``And 2 then flattenAnd (e.getArg! 0) ++ flattenAnd (e.getArg! 1) else [e]

partial def flattenAndWhnfAux (cur : Expr) (rem : Nat) : MetaM (Except String (List Expr × Nat)) := do
  if rem == 0 then return .error "DELTA_EXPANSION_BOUND_EXCEEDED"
  let cur' ← whnf cur
  if cur'.isAppOfArity ``And 2 then
    match ← flattenAndWhnfAux (cur'.getArg! 0) (rem - 1) with
    | .error code => return .error code
    | .ok (l, rem1) =>
      match ← flattenAndWhnfAux (cur'.getArg! 1) rem1 with
      | .error code => return .error code
      | .ok (r, rem2) => return .ok (l ++ r, rem2)
  else
    return .ok ([cur], rem)

def flattenAndWhnf (e : Expr) (fuel : Nat := 512) : MetaM (Except String (List Expr)) := do
  match ← flattenAndWhnfAux e fuel with
  | .ok (xs, _) => return .ok xs
  | .error code => return .error code

def splitTopAnd (e : Expr) : List Expr :=
  flattenAnd e

def sortLevelOfType (ty : Expr) : MetaM Level := do
  match ← whnf (← inferType ty) with
  | .sort u => return u
  | _ => throwError "expected type sort"

def mkExistsExpr (dom : Expr) (vname : Name) (fvar body : Expr) : MetaM Expr := do
  let u ← sortLevelOfType dom
  let lam ← mkLambdaFVars #[fvar] body
  let lamNamed := match lam with | .lam _ d b bi => Expr.lam vname d b bi | other => other
  return mkApp2 (mkConst ``Exists [u]) dom lamNamed

partial def buildMultiExists (binders : List (Name × Expr)) (mkCore : Array Expr → MetaM Expr) (acc : Array Expr := #[]) : MetaM Expr := do
  match binders with
  | [] => mkCore acc
  | (nm, dom) :: rest =>
    let domInst := dom.instantiateRev acc
    withLocalDeclD nm domInst fun x => do
      mkExistsExpr domInst nm x (← buildMultiExists rest mkCore (acc.push x))

partial def validateDataType (initEnv fullEnv : Environment) (carrierFVars : Std.HashSet FVarId) (ty : Expr) : MetaM (Except String Unit) := do
  if (← whnf (← inferType ty)) == .sort .zero then return .error "FORBIDDEN_CTX_PROOF_FIELD"
  let t ← whnf ty
  match t with
  | .fvar fid => return if carrierFVars.contains fid then .ok () else .error "FORBIDDEN_CTX_TYPE"
  | .forallE _ dom body bi =>
    if bi == .instImplicit then return .error "FORBIDDEN_CTX_TYPECLASS"
    if body.hasLooseBVars then return .error "FORBIDDEN_CTX_TYPE"
    match ← validateDataType initEnv fullEnv carrierFVars dom with
    | .error e => return .error e
    | .ok () => validateDataType initEnv fullEnv carrierFVars body
  | .sort _ => return .error "FORBIDDEN_CTX_TYPE"
  | _ =>
    let args := t.getAppArgs
    match t.getAppFn with
    | .const cname _ =>
      if cname == ``Subtype then return .error "FORBIDDEN_CTX_SUBTYPE"
      else if cname == ``PSigma || cname == ``Sigma then return .error "FORBIDDEN_CTX_PSIGMA"
      else if cname == ``PLift || cname == ``ULift then return .error "FORBIDDEN_CTX_PLIFT"
      else if isClass fullEnv cname then return .error "FORBIDDEN_CTX_TYPECLASS"
      else if (cname == ``Nat || cname == ``Int || cname == ``Bool) && args.isEmpty then return .ok ()
      else if (cname == ``List || cname == ``Option) && args.size == 1 then
        validateDataType initEnv fullEnv carrierFVars args[0]!
      else if cname == ``Prod && args.size == 2 then
        match ← validateDataType initEnv fullEnv carrierFVars args[0]! with
        | .error e => return .error e
        | .ok () => validateDataType initEnv fullEnv carrierFVars args[1]!
      else
        match fullEnv.find? cname with
        | some (.inductInfo _) =>
          return if initEnv.contains cname then .error "FORBIDDEN_CTX_TYPE" else .error "FORBIDDEN_CUSTOM_INDUCTIVE"
        | _ => return .error "FORBIDDEN_CTX_TYPE"
    | _ => return .error "FORBIDDEN_CTX_TYPE"

inductive FieldKind | carrier | relation (arity : Nat) | passive

def peelRelationTelescope (ty : Expr) : MetaM (Option (List (Name × Expr))) := do
  let mut cur ← whnf ty; let mut revBinders : List (Name × Expr) := []
  for _ in [0:64] do
    match cur with
    | .forallE nm dom body bi =>
      if bi != .default || body.hasLooseBVars then return none
      revBinders := (nm, dom) :: revBinders; cur ← whnf body
    | .sort .zero => return if revBinders.isEmpty then none else some revBinders.reverse
    | _ => return none
  return none

structure CtxAnalysis where
  levelParams : List Name
  ctxLvls : List Level
  ctxType : Expr
  hasRelationField : Bool
  exemptApplied : Array String
  buildND : Expr → MetaM (Expr × Array Expr × Array Expr)

def analyzeCtx (initEnv fullEnv : Environment) (exemptSet : Std.HashSet String) : MetaM (Except String CtxAnalysis) := do
  let some (.inductInfo indVal) := fullEnv.find? `Ctx | return .error "MISSING_CTX"
  let some structInfo := getStructureInfo? fullEnv `Ctx | return .error "MISSING_CTX"
  if indVal.numParams != 0 || indVal.numIndices != 0 || indVal.isRec || indVal.ctors != [`Ctx.mk] then
    return .error "FORBIDDEN_CTX_TYPE"
  let some (.ctorInfo ctorVal) := fullEnv.find? `Ctx.mk | return .error "MISSING_CTX"
  let lvlParams := indVal.levelParams; let ctxLvls := lvlParams.map Level.param
  let ctxExpr := mkConst `Ctx ctxLvls
  let ctorTy := ctorVal.type.instantiateLevelParams ctorVal.levelParams ctxLvls
  let fieldCheck ← forallTelescope ctorTy fun fvars _ => do
    if fvars.size != structInfo.fieldNames.size then return Except.error "FORBIDDEN_CTX_TYPE"
    let mut carrierFVars : Std.HashSet FVarId := {}; let mut kinds : Array (Name × FieldKind) := #[]
    for i in [:fvars.size] do
      let fv := fvars[i]!; let fname := structInfo.fieldNames[i]!; let ldecl ← fv.fvarId!.getDecl
      if ldecl.binderInfo == .instImplicit then return .error "FORBIDDEN_CTX_TYPECLASS"
      if ldecl.binderInfo != .default then return .error "FORBIDDEN_CTX_TYPE"
      if (← whnf (← inferType ldecl.type)) == .sort .zero then return .error "FORBIDDEN_CTX_PROOF_FIELD"
      let ftyWhnf ← whnf ldecl.type
      match ftyWhnf with
      | .sort .zero => kinds := kinds.push (fname, .passive)
      | .sort (.succ _) => carrierFVars := carrierFVars.insert fv.fvarId!; kinds := kinds.push (fname, .carrier)
      | _ =>
        if let some relBinders ← peelRelationTelescope ftyWhnf then
          for (_, dom) in relBinders do
            if let .error code ← validateDataType initEnv fullEnv carrierFVars dom then return .error code
          kinds := kinds.push (fname, .relation relBinders.length)
        else
          match ← validateDataType initEnv fullEnv carrierFVars ftyWhnf with
          | .error code => return .error code
          | .ok () => kinds := kinds.push (fname, .passive)
    return .ok kinds
  match fieldCheck with
  | .error code => return .error code
  | .ok fieldKinds =>
    let hasRel := fieldKinds.any fun (_, fk) => match fk with | .relation _ => true | _ => false
    let appliedExempt := fieldKinds.filterMap fun (fn, fk) =>
      match fk with
      | .carrier | .relation _ => if exemptSet.contains fn.toString then some fn.toString else none
      | .passive => none
    let mkNDFor (c : Expr) : MetaM (Expr × Array Expr × Array Expr) := do
      let mut allClauses : List Expr := []; let mut carrierClauses : Array Expr := #[]; let mut relSubClauses : Array Expr := #[]
      for (fname, fkind) in fieldKinds do
        if !exemptSet.contains fname.toString then
          let proj ← mkProjection c fname
          match fkind with
          | .passive => pure ()
          | .carrier =>
            let uX ← sortLevelOfType proj
            let cl ← withLocalDeclD `a proj fun a => do
              mkExistsExpr proj `a a (← withLocalDeclD `b proj fun b => mkExistsExpr proj `b b (mkApp3 (mkConst ``Ne [uX]) proj a b))
            carrierClauses := carrierClauses.push cl; allClauses := allClauses ++ [cl]
          | .relation _ =>
            let some relBinders ← peelRelationTelescope (← inferType proj) | throwError "expected relation telescope"
            let posB := relBinders.zipIdx.map fun ((_, d), idx) => (Name.mkSimple s!"x{idx + 1}", d)
            let negB := relBinders.zipIdx.map fun ((_, d), idx) => (Name.mkSimple s!"y{idx + 1}", d)
            let posEx ← buildMultiExists posB fun xs => pure (mkAppN proj xs)
            let negEx ← buildMultiExists negB fun ys => pure (mkApp (mkConst ``Not []) (mkAppN proj ys))
            relSubClauses := relSubClauses.push posEx |>.push negEx
            allClauses := allClauses ++ [mkApp2 (mkConst ``And []) posEx negEx]
      return (mkAndRight allClauses, carrierClauses, relSubClauses)
    return .ok { levelParams := lvlParams, ctxLvls := ctxLvls, ctxType := ctxExpr, hasRelationField := hasRel, exemptApplied := appliedExempt, buildND := mkNDFor }

partial def exprNodeCount (e : Expr) (cap : Nat) : Nat :=
  let rec go (cur : Expr) (fuel : Nat) : Nat :=
    if fuel == 0 then cap + 1 else
      match cur with
      | .app f a => let c1 := go f (fuel - 1); if c1 > cap then cap + 1 else 1 + c1 + go a (fuel - 1)
      | .lam _ d b _ | .forallE _ d b _ => let c1 := go d (fuel - 1); if c1 > cap then cap + 1 else 1 + c1 + go b (fuel - 1)
      | .letE _ t v b _ => let c1 := go t (fuel - 1) + go v (fuel - 1); if c1 > cap then cap + 1 else 1 + c1 + go b (fuel - 1)
      | .mdata _ i | .proj _ _ i => 1 + go i (fuel - 1)
      | _ => 1
  go e (cap + 2)

def checkT0AndExpandDelta (initEnv fullEnv : Environment) (ca : CtxAnalysis) (forbiddenTargets allowedCtxConsts : Std.HashSet Name) (deltaInfo : ConstantInfo) : MetaM (Bool × String × String × Option Expr) := do
  let some rawVal := deltaInfo.value? | return (false, "DELTA_NOT_DEFINITION", "", none)
  let initUsed := deltaInfo.type.getUsedConstants ++ rawVal.getUsedConstants
  if initUsed.any forbiddenTargets.contains then
    return (false, "DELTA_REFERENCES_GAMMA_OR_TARGET", "", none)
  let mut visited : Std.HashSet Name := {}
  let mut queue : Array Name := #[]
  for cn in initUsed do
    if !initEnv.contains cn && !allowedCtxConsts.contains cn && !visited.contains cn then
      visited := visited.insert cn
      queue := queue.push cn
  let mut qIdx : Nat := 0
  let mut unfoldedDefs : Nat := 0
  for _ in [0:513] do
    if qIdx >= queue.size then break
    let cn := queue[qIdx]!
    qIdx := qIdx + 1
    match fullEnv.find? cn with
    | some (.defnInfo dv) =>
      unfoldedDefs := unfoldedDefs + 1
      if unfoldedDefs > 512 then
        return (false, "DELTA_EXPANSION_BOUND_EXCEEDED", "", none)
      let depConsts := dv.type.getUsedConstants ++ dv.value.getUsedConstants
      if depConsts.any forbiddenTargets.contains then
        return (false, "DELTA_REFERENCES_GAMMA_OR_TARGET", "", none)
      for nextCn in depConsts do
        if !initEnv.contains nextCn && !allowedCtxConsts.contains nextCn && !visited.contains nextCn then
          visited := visited.insert nextCn
          queue := queue.push nextCn
    | _ =>
      return (false, "DELTA_CONTAINS_NON_INIT_CONSTANT", "", none)
  let mut cur := rawVal.instantiateLevelParams deltaInfo.levelParams ca.ctxLvls
  let maxNodes := 10000
  if exprNodeCount cur maxNodes > maxNodes then return (false, "DELTA_EXPANSION_BOUND_EXCEEDED", "", none)
  for _ in [0:64] do
    let used := cur.getUsedConstants
    if used.any forbiddenTargets.contains then
      return (false, "DELTA_REFERENCES_GAMMA_OR_TARGET", "", none)
    let toUnfold := used.filter fun c => !initEnv.contains c && !allowedCtxConsts.contains c && !forbiddenTargets.contains c
    if toUnfold.isEmpty then break
    if toUnfold.any fun c => match fullEnv.find? c with | some (.defnInfo _) => false | _ => true then
      return (false, "DELTA_CONTAINS_NON_INIT_CONSTANT", "", some cur)
    let next := cur.replace fun sub =>
      match sub with
      | .const cn lvls =>
        if !initEnv.contains cn && !allowedCtxConsts.contains cn && !forbiddenTargets.contains cn then
          match fullEnv.find? cn with | some (.defnInfo dv) => some (dv.value.instantiateLevelParams dv.levelParams lvls) | _ => none
        else none
      | _ => none
    if next.getUsedConstants.any forbiddenTargets.contains then
      return (false, "DELTA_REFERENCES_GAMMA_OR_TARGET", "", none)
    if exprNodeCount next maxNodes > maxNodes then return (false, "DELTA_EXPANSION_BOUND_EXCEEDED", "", none)
    cur ← Core.transform next (post := fun e => pure (.done e.headBeta))
    if exprNodeCount cur maxNodes > maxNodes then return (false, "DELTA_EXPANSION_BOUND_EXCEEDED", "", none)
  for c in cur.getUsedConstants do
    if forbiddenTargets.contains c then return (false, "DELTA_REFERENCES_GAMMA_OR_TARGET", "", some cur)
    if !initEnv.contains c && !allowedCtxConsts.contains c then return (false, "DELTA_CONTAINS_NON_INIT_CONSTANT", "", some cur)
  let falsePred := Expr.lam `c ca.ctxType (mkConst ``False []) .default
  if (← isDefEq cur falsePred) || (← isDefEq (mkConst `Claim.delta ca.ctxLvls) falsePred) then
    return (false, "DELTA_TRIVIALLY_FALSE", "", some cur)
  let ppStr ← withLocalDeclD `c ca.ctxType fun c => return (← PrettyPrinter.ppExpr ((cur.beta #[c]).headBeta)).pretty
  return (true, "", ppStr, some cur)

def kernelCheckThm (env : Environment) (auditName : Name) (lvlParams : List Name) (expectedTy val : Expr) : Bool :=
  (env.addDeclCore 0 4096 (.thmDecl { name := auditName, levelParams := lvlParams, type := expectedTy, value := val }) none true).isOk

def kernelCheckDef (env : Environment) (auditName : Name) (lvlParams : List Name) (expectedTy val : Expr) : Bool :=
  (env.addDeclCore 0 4096 (.defnDecl { name := auditName, levelParams := lvlParams, type := expectedTy, value := val, hints := .abbrev, safety := .safe }) none true).isOk

def listContainsDefEq (haystack : List Expr) (needle : Expr) : MetaM Bool := do
  for item in haystack do
    if ← withoutModifyingState (isDefEq item needle) then return true
  return false

def classifyExistentialMismatch (ca : CtxAnalysis) (actualType : Expr) (mkRestConjuncts : Expr → MetaM (List Expr)) : MetaM String := do
  let actWhnf ← whnf actualType
  if !actWhnf.isAppOfArity ``Exists 2 then return "INVALID_SLOT_SIGNATURE"
  if !(← withoutModifyingState (isDefEq (actWhnf.getArg! 0) ca.ctxType)) then return "INVALID_SLOT_SIGNATURE"
  withLocalDeclD `c ca.ctxType fun c => do
    let actFlat := flattenAnd ((mkApp (actWhnf.getArg! 1) c).headBeta)
    let restList ← mkRestConjuncts c
    if actFlat.length < restList.length then return "INVALID_SLOT_SIGNATURE"
    let splitIdx := actFlat.length - restList.length
    let prefixConj := actFlat.take splitIdx; let tailConj := actFlat.drop splitIdx
    for (a, b) in tailConj.zip restList do
      if !(← withoutModifyingState (isDefEq a b)) then return "INVALID_SLOT_SIGNATURE"
    let (_, carrierClauses, relSubClauses) ← ca.buildND c
    for rc in relSubClauses do
      if !(← listContainsDefEq prefixConj rc) then return "INVALID_SLOT_ND_RELATION"
    for cc in carrierClauses do
      if !(← listContainsDefEq prefixConj cc) then
        return if ca.hasRelationField then "INVALID_SLOT_ND_RELATION" else "INVALID_SLOT_ND_CARRIER"
    return if ca.hasRelationField then "INVALID_SLOT_ND_RELATION" else "INVALID_SLOT_ND_CARRIER"

def mkRejectJson (code detail : String) (echoCtx := "") (echoGamma := "") (echoPhi := "") (echoDelta := "") : Json :=
  Json.mkObj [
    ("ok", .bool false), ("rejected", .bool true), ("rejection_code", .str code), ("detail", .str detail),
    ("echoed_definitions", Json.mkObj [("Ctx", .str echoCtx), ("Gamma", .str echoGamma), ("phi", .str echoPhi), ("delta", .str echoDelta), ("delta_expanded", .str "")])
  ]

def runMetaM {α : Type} (env : Environment) (act : MetaM α) : IO α := do
  let coreCtx : Core.Context := { fileName := "<audit>", fileMap := default, maxHeartbeats := 0, maxRecDepth := 4096 }
  match ← (act.run' {} {}).run' coreCtx { env := env } |>.toBaseIO with
  | .ok res => return res
  | .error err => throw <| IO.userError (← err.toMessageData.toString)

def runFullAudit (initParseEnv : Environment) (axPath clPath targetName exemptCsv : String) : IO Json := do
  let axSrc ← readLeanSource axPath; let clSrc ← readLeanSource clPath
  let axScan ← scanSourceFile initParseEnv axSrc "ProjectAxioms.lean" true targetName
  if !axScan.ok then return mkRejectJson (axScan.rejectionCode.getD "FORBIDDEN_SYNTAX") axScan.detail
  let clScan ← scanSourceFile initParseEnv clSrc "Claim.lean" false targetName
  if !clScan.ok then
    return mkRejectJson (clScan.rejectionCode.getD "FORBIDDEN_SYNTAX") clScan.detail axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
  let initPureEnv ← importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := false)
  let fullEnv ← try
    importModules #[{ module := `Init }, { module := `ProjectAxioms }, { module := `Claim }] {} (trustLevel := 0) (loadExts := false)
  catch e =>
    return mkRejectJson "COMPILE_OR_IMPORT_ERROR" (toString e) axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

  let mut newConsts : Std.HashMap Name ConstantInfo := {}; let mut axConsts : Std.HashSet Name := {}; let mut claimConstNames : Array Name := #[]
  let modNames := fullEnv.header.moduleNames; let modData := fullEnv.header.moduleData
  for idx in [:modNames.size] do
    let mname := modNames[idx]!
    if mname == `ProjectAxioms || mname == `Claim then
      for ci in modData[idx]!.constants do
        let cname := ci.name; newConsts := newConsts.insert cname ci
        if mname == `ProjectAxioms then axConsts := axConsts.insert cname
        if mname == `Claim then claimConstNames := claimConstNames.push cname
        let usedInCi := ci.type.getUsedConstants ++ (match ci.value? with | some v => v.getUsedConstants | none => #[])
        if forbiddenCompilerAxioms.contains cname || usedInCi.any forbiddenCompilerAxioms.contains then
          return mkRejectJson "FORBIDDEN_EXTRA_AXIOM" s!"forbidden compiler trust axiom in {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
        match ci with
        | .axiomInfo _ | .opaqueInfo _ =>
          return mkRejectJson "FORBIDDEN_EXTRA_AXIOM" s!"forbidden axiom/opaque {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
        | .inductInfo _ =>
          if mname != `ProjectAxioms || cname != `Ctx then
            return mkRejectJson "FORBIDDEN_CUSTOM_INDUCTIVE" s!"forbidden inductive {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
        | _ => pure ()
        if ci.isUnsafe || (Compiler.getImplementedBy? fullEnv cname).isSome || isExtern fullEnv cname then
          return mkRejectJson "FORBIDDEN_DECL_ATTRIBUTE" s!"forbidden runtime attribute on {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

  let usedAxiomsRes ← runMetaM fullEnv do
    let mut s : Std.HashSet Name := {}
    for (cname, _) in newConsts.toList do
      for ax in (← Lean.collectAxioms cname) do
        if forbiddenCompilerAxioms.contains ax || !allowedAxioms.contains ax then
          return Except.error s!"disallowed axiom {ax} in {cname}"
        s := s.insert ax
    return Except.ok s
  let usedAxiomSet ← match usedAxiomsRes with
    | .error msg => return mkRejectJson "FORBIDDEN_EXTRA_AXIOM" msg axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
    | .ok s => pure s

  try discard <| Lean.Kernel.Environment.replay newConsts initPureEnv.toKernelEnv
  catch e => return mkRejectJson "KERNEL_REPLAY_FAILED" (toString e) axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

  let mut exemptSet : Std.HashSet String := {}
  for piece in exemptCsv.splitOn "," do
    let t := piece.trimAscii.toString; if !t.isEmpty then exemptSet := exemptSet.insert t

  runMetaM fullEnv do
    match ← analyzeCtx initPureEnv fullEnv exemptSet with
    | .error code => return mkRejectJson code "Ctx grammar validation failed" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
    | .ok ca =>
      if (fullEnv.find? `Gamma).isSome && (fullEnv.find? `Γ).isSome then
        return mkRejectJson "MISSING_OR_INVALID_GAMMA" "ambiguous Gamma and Γ" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let tgtName := Name.mkSimple targetName
      if targetName == "Gamma" || targetName == "Γ" then
        return mkRejectJson "MISSING_OR_INVALID_TARGET" "target cannot alias Gamma" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let gammaName? := if axConsts.contains `Gamma then some `Gamma else if axConsts.contains `Γ then some `Γ else none
      let some gammaName := gammaName? | return mkRejectJson "MISSING_OR_INVALID_GAMMA" "missing Gamma/Γ" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      if tgtName == gammaName then
        return mkRejectJson "MISSING_OR_INVALID_TARGET" "target cannot alias Gamma" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      if !axConsts.contains tgtName then
        return mkRejectJson "MISSING_OR_INVALID_TARGET" s!"missing {targetName}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let some gammaInfo := fullEnv.find? gammaName | return mkRejectJson "MISSING_OR_INVALID_GAMMA" "missing Gamma" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let some phiInfo := fullEnv.find? tgtName | return mkRejectJson "MISSING_OR_INVALID_TARGET" s!"missing {targetName}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      match gammaInfo, phiInfo with
      | .defnInfo _, .defnInfo _ => pure ()
      | _, _ => return mkRejectJson "INVALID_SLOT_SIGNATURE" "Gamma and target must be definitions" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      let predTy := Expr.forallE `c ca.ctxType (.sort .zero) .default
      if gammaInfo.levelParams.length != ca.levelParams.length || !kernelCheckDef fullEnv `__audit_Gamma ca.levelParams predTy (mkConst gammaName ca.ctxLvls) then
        return mkRejectJson "MISSING_OR_INVALID_GAMMA" "Gamma must be Ctx -> Prop" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      if phiInfo.levelParams.length != ca.levelParams.length || !kernelCheckDef fullEnv `__audit_phi ca.levelParams predTy (mkConst tgtName ca.ctxLvls) then
        return mkRejectJson "MISSING_OR_INVALID_TARGET" "target must be Ctx -> Prop" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      let gammaConst := mkConst gammaName ca.ctxLvls; let phiConst := mkConst tgtName ca.ctxLvls
      let mut allowedCtxConsts : Std.HashSet Name := {`Ctx, `Ctx.mk, `Ctx.rec, `Ctx.casesOn, `Ctx.recOn}
      if let some sinfo := getStructureInfo? fullEnv `Ctx then
        for fi in sinfo.fieldInfo do allowedCtxConsts := allowedCtxConsts.insert fi.projFn
      let forbiddenTargets : Std.HashSet Name := {`Gamma, `Γ, tgtName}

      let mut hasDelta := false; let mut t0Ok := false; let mut t0Reason := ""; let mut deltaExpanded := ""
      let mut flattenOverflow := false; let mut deltaConjCount : Nat := 0; let mut deltaConjFns : Array (Expr → Expr) := #[]
      if let some dinfo := fullEnv.find? `Claim.delta then
        hasDelta := true
        match dinfo with
        | .defnInfo dv =>
          if dinfo.levelParams.length != ca.levelParams.length || !kernelCheckDef fullEnv `__audit_delta ca.levelParams predTy (mkConst `Claim.delta ca.ctxLvls) then
            return mkRejectJson "INVALID_SLOT_SIGNATURE" "Claim.delta must be Ctx -> Prop" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
          let (ok0, rsn0, expStr, expOpt) ← checkT0AndExpandDelta initPureEnv fullEnv ca forbiddenTargets allowedCtxConsts dinfo
          t0Ok := ok0; t0Reason := rsn0; deltaExpanded := expStr
          let dval := dv.value.instantiateLevelParams dv.levelParams ca.ctxLvls
          let effDelta := expOpt.getD dval
          let partsRes ← withLocalDeclD `c ca.ctxType fun c => do
            match ← flattenAndWhnf ((effDelta.beta #[c]).headBeta) with
            | .error code => return Except.error code
            | .ok cjs =>
              let mut fns : Array (Expr → Expr) := #[]
              for cj in cjs do
                let lam ← mkLambdaFVars #[c] cj
                fns := fns.push (fun x => (lam.beta #[x]).headBeta)
              return Except.ok fns
          match partsRes with
          | .error code =>
            flattenOverflow := true; t0Ok := false
            if t0Reason.isEmpty then t0Reason := code
            deltaExpanded := ""; deltaConjFns := #[]; deltaConjCount := 0
          | .ok parts =>
            deltaConjFns := parts; deltaConjCount := parts.size
        | _ => return mkRejectJson "INVALID_SLOT_SIGNATURE" "Claim.delta must be def" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      for cname in claimConstNames do
        if let .str `Claim short := cname then
          if !hasDelta && (short == "cond_proof" || short == "delta_nec" || short == "delta_t2" || short == "delta_t3") then
            return mkRejectJson "INVALID_SLOT_SIGNATURE" s!"{cname} without delta" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
          if let some idx := isDeltaT1SlotName short then
            if !hasDelta || idx < 1 || idx > deltaConjCount then
              let rcode := if hasDelta && flattenOverflow then "DELTA_EXPANSION_BOUND_EXCEEDED" else "INVALID_SLOT_SIGNATURE"
              return mkRejectJson rcode s!"invalid {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      let mkUnivExpected (mkBody : Expr → Expr) : MetaM Expr := withLocalDeclD `c ca.ctxType fun c => mkForallFVars #[c] (mkBody c)
      let mkExistExpected (mkRest : Expr → List Expr) : MetaM Expr := withLocalDeclD `c ca.ctxType fun c => do
        let (nd, _, _) ← ca.buildND c; mkExistsExpr ca.ctxType `c c (mkAndRight (nd :: mkRest c))
      let checkUnivSlot (slotName : Name) (expectedTy : Expr) : MetaM (Except String Bool) := do
        match fullEnv.find? slotName with
        | none => return .ok false
        | some sinfo =>
          if sinfo.levelParams.length != ca.levelParams.length then return .error "INVALID_SLOT_SIGNATURE"
          return if kernelCheckThm fullEnv (Name.mkSimple s!"__audit_{slotName}") ca.levelParams expectedTy (mkConst slotName ca.ctxLvls)
                 then .ok true else .error "INVALID_SLOT_SIGNATURE"
      let checkExistSlot (slotName : Name) (mkRest : Expr → List Expr) : MetaM (Except String Bool) := do
        match fullEnv.find? slotName with
        | none => return .ok false
        | some sinfo =>
          if sinfo.levelParams.length != ca.levelParams.length then return .error "INVALID_SLOT_SIGNATURE"
          let expectedTy ← mkExistExpected mkRest
          if kernelCheckThm fullEnv (Name.mkSimple s!"__audit_{slotName}") ca.levelParams expectedTy (mkConst slotName ca.ctxLvls) then
            return .ok true
          else return .error (← classifyExistentialMismatch ca sinfo.type (fun c => pure (mkRest c)))

      let exGamma ← withLocalDeclD `c ca.ctxType fun c => mkExistsExpr ca.ctxType `c c (mkApp gammaConst c)
      let tyInconsistent := mkApp (mkConst ``Not []) exGamma
      let tyProved ← mkUnivExpected fun c => Expr.forallE `_ (mkApp gammaConst c) (mkApp phiConst c) .default
      let tyRefuted ← mkUnivExpected fun c => Expr.forallE `_ (mkApp gammaConst c) (mkApp (mkConst ``Not []) (mkApp phiConst c)) .default

      let sInc ← checkUnivSlot `Claim.inconsistent tyInconsistent
      if let .error c := sInc then return mkRejectJson c "inconsistent" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let sCon ← checkExistSlot `Claim.consistent (fun c => [mkApp gammaConst c])
      if let .error c := sCon then return mkRejectJson c "consistent" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let sPrv ← checkUnivSlot `Claim.proved tyProved
      if let .error c := sPrv then return mkRejectJson c "proved" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let sRef ← checkUnivSlot `Claim.refuted tyRefuted
      if let .error c := sRef then return mkRejectJson c "refuted" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let sMP ← checkExistSlot `Claim.model_pos (fun c => [mkApp gammaConst c, mkApp phiConst c])
      if let .error c := sMP then return mkRejectJson c "model_pos" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
      let sMN ← checkExistSlot `Claim.model_neg (fun c => [mkApp gammaConst c, mkApp (mkConst ``Not []) (mkApp phiConst c)])
      if let .error c := sMN then return mkRejectJson c "model_neg" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      let mut bCond := false; let mut bNec := false; let mut bT2 := false; let mut bT3 := false; let mut t1Ver : Array Bool := #[]
      if hasDelta then
        let dC := mkConst `Claim.delta ca.ctxLvls
        let tyCond ← mkUnivExpected fun c => Expr.forallE `_ (mkApp gammaConst c) (Expr.forallE `_ (mkApp dC c) (mkApp phiConst c) .default) .default
        let tyNec ← mkUnivExpected fun c => Expr.forallE `_ (mkApp gammaConst c) (Expr.forallE `_ (mkApp phiConst c) (mkApp dC c) .default) .default
        match ← checkUnivSlot `Claim.cond_proof tyCond with | .error c => return mkRejectJson c "cond_proof" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta | .ok v => bCond := v
        match ← checkUnivSlot `Claim.delta_nec tyNec with | .error c => return mkRejectJson c "delta_nec" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta | .ok v => bNec := v
        match ← checkExistSlot `Claim.delta_t2 (fun c => [mkApp gammaConst c, mkApp dC c]) with | .error c => return mkRejectJson c "delta_t2" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta | .ok v => bT2 := v
        match ← checkExistSlot `Claim.delta_t3 (fun c => [mkApp gammaConst c, mkApp phiConst c, mkApp (mkConst ``Not []) (mkApp dC c)]) with | .error c => return mkRejectJson c "delta_t3" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta | .ok v => bT3 := v
        for idx in [:deltaConjCount] do
          let slotNm := Name.mkStr `Claim s!"delta_t1_{idx + 1}"
          let mkT1Rest (c : Expr) : List Expr :=
            let others := (List.range deltaConjCount).filterMap fun j => if j == idx then none else some ((deltaConjFns[j]!) c)
            let negPhi := mkApp (mkConst ``Not []) (mkApp phiConst c)
            if others.isEmpty then [mkApp gammaConst c, negPhi] else [mkApp gammaConst c, mkAndRight others, negPhi]
          match ← checkExistSlot slotNm mkT1Rest with | .error c => return mkRejectJson c "delta_t1" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta | .ok v => t1Ver := t1Ver.push v

      let getOk : Except String Bool → Bool | .ok b => b | .error _ => false
      return Json.mkObj [
        ("ok", .bool true), ("rejected", .bool false), ("rejection_code", .null), ("target_name", .str targetName),
        ("has_delta", .bool hasDelta), ("t0_ok", .bool t0Ok), ("t0_reason", .str t0Reason),
        ("delta_conjunct_count", .num deltaConjCount), ("delta_t1_verified", .arr (t1Ver.map .bool)),
        ("exempt_nd_fields", .arr (ca.exemptApplied.map .str)),
        ("used_axioms", .arr (usedAxiomSet.toList.map (.str ∘ toString)).toArray),
        ("slots", Json.mkObj [
          ("inconsistent", .bool (getOk sInc)), ("consistent", .bool (getOk sCon)),
          ("proved", .bool (getOk sPrv)), ("refuted", .bool (getOk sRef)),
          ("model_pos", .bool (getOk sMP)), ("model_neg", .bool (getOk sMN)),
          ("cond_proof", .bool bCond), ("delta_nec", .bool bNec), ("delta_t2", .bool bT2), ("delta_t3", .bool bT3)
        ]),
        ("echoed_definitions", Json.mkObj [
          ("Ctx", .str axScan.echoCtx), ("Gamma", .str axScan.echoGamma), ("phi", .str axScan.echoPhi),
          ("delta", .str clScan.echoDelta), ("delta_expanded", .str deltaExpanded)
        ])
      ]

def formatZName (idx : Nat) : String :=
  if idx < 10 then s!"Z_00{idx}" else if idx < 100 then s!"Z_0{idx}" else s!"Z_{idx}"

def replaceLastIdentSegment (rawIdent newShort : String) : String :=
  match (rawIdent.splitOn ".").reverse with
  | [] => newShort
  | _ :: revPrefix => String.intercalate "." (revPrefix.reverse ++ [newShort])

partial def findIdentWithId (stx : Syntax) (target : Name) : Option Syntax :=
  match stx with
  | .ident _ _ id _ => if id == target || id.toString == target.toString then some stx else none
  | .node _ _ args => args.findSome? (findIdentWithId · target)
  | _ => none

def applyByteEdits (src : String) (edits : Std.HashMap Nat (Nat × String)) : String := Id.run do
  let sorted := edits.toList.toArray.qsort (fun a b => a.1 > b.1)
  let mut out := src; let mut prevStart := src.rawEndPos.byteIdx + 1
  for (sByte, (eByte, repl)) in sorted do
    if eByte <= prevStart && sByte <= eByte then
      out := String.Pos.Raw.extract out ⟨0⟩ ⟨sByte⟩ ++ repl ++ String.Pos.Raw.extract out ⟨eByte⟩ out.rawEndPos
      prevStart := sByte
  return out

def elaborateOnBaseEnv (baseEnv : Environment) (src fileName : String) : IO (Environment × Array Syntax × PersistentArray InfoTree) := do
  let ictx := Parser.mkInputContext src fileName
  let (_, pstate, msgs) ← Parser.parseHeader ictx
  if msgs.hasErrors then throw <| IO.userError s!"header error in {fileName}"
  let fstate ← Elab.IO.processCommands ictx pstate { (Command.mkState baseEnv msgs {}) with infoState := { enabled := true } }
  if fstate.commandState.messages.hasErrors then
    let mut errs : List String := []
    for m in fstate.commandState.messages.toList do
      if m.severity == .error then errs := errs ++ [← m.data.toString]
    throw <| IO.userError s!"elaboration error in {fileName}: {String.intercalate "; " errs}"
  return (fstate.commandState.env, fstate.commands, fstate.commandState.infoState.trees)

def collectFileEdits (src : String) (cmds : Array Syntax) (trees : PersistentArray InfoTree)
    (constShortMap fieldShortMap : Std.HashMap Name String) : IO String := do
  let mut edits : Std.HashMap Nat (Nat × String) := {}
  let addSpan (stx : Syntax) (repl : String) (m : Std.HashMap Nat (Nat × String)) :=
    match stx.getPos? (canonicalOnly := true), stx.getTailPos? (canonicalOnly := true) with
    | some b, some e => m.insert b.byteIdx (e.byteIdx, repl)
    | _, _ => m
  let mut nsStack : List Name := []
  for cmd in cmds do
    let k := cmd.getKind
    if k == `Lean.Parser.Command.namespace then nsStack := nsStack ++ cmd[1].getId.components
    else if k == `Lean.Parser.Command.section then
      let n := if cmd[2].getArgs.isEmpty then 1 else cmd[2][0].getId.components.length
      nsStack := nsStack ++ List.replicate n Name.anonymous
    else if k == `Lean.Parser.Command.end then
      let n := if cmd[1].getArgs.isEmpty then 1 else cmd[1][0].getId.components.length
      nsStack := nsStack.take (nsStack.length - n)
    else if k == `Lean.Parser.Command.declaration then
      let inner := cmd[1]; let ik := inner.getKind
      if ik == `Lean.Parser.Command.structure && getDeclShortName inner == `Ctx then
        for fb in inner[4][2][0].getArgs do
          if fb.getKind == `Lean.Parser.Command.structSimpleBinder then
            if let some newF := fieldShortMap.get? fb[1].getId then edits := addSpan fb[1] newF edits
          else if fb.getKind == `Lean.Parser.Command.structExplicitBinder then
            for fId in fb[2].getArgs do
              if let some newF := fieldShortMap.get? fId.getId then edits := addSpan fId newF edits
      else if ik == `Lean.Parser.Command.definition || ik == `Lean.Parser.Command.theorem then
        let idStx := inner[1][0]
        let curNs := nsStack.foldl (fun acc n => if n.isAnonymous then acc else acc ++ n) Name.anonymous
        let fullNm := resolveScopedDeclName curNs idStx.getId
        if let some newShort := constShortMap.get? fullNm then
          edits := addSpan idStx (replaceLastIdentSegment (extractRawSlice src idStx) newShort) edits
  let infoEditsRef ← IO.mkRef edits
  for tree in trees do
    tree.visitM' (postNode := fun _ info _ => do
      match info with
      | .ofFieldInfo fi =>
        if let some newShort := constShortMap.get? fi.projName then
          let fnameStr := fi.fieldName.toString
          let stx := if let some sub := findIdentWithId fi.stx fi.fieldName then sub else fi.stx
          if let (some b, some e) := (stx.getPos? (canonicalOnly := false), stx.getTailPos? (canonicalOnly := false)) then
            let slice := String.Pos.Raw.extract src b e
            if slice == fnameStr then
              infoEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, newShort))
            else if slice.endsWith ("." ++ fnameStr) then
              let fStart := e.byteIdx - fnameStr.utf8ByteSize
              infoEditsRef.modify (fun m => m.insert fStart (e.byteIdx, newShort))
      | .ofTermInfo ti =>
        if !ti.isBinder then
          if let .const cname _ := ti.expr.consumeMData then
            if let some newShort := constShortMap.get? cname then
              if let (some b, some e) := (ti.stx.getPos? (canonicalOnly := false), ti.stx.getTailPos? (canonicalOnly := false)) then
                let rawTxt := String.Pos.Raw.extract src b e
                let origLast := match cname with | .str _ s => s | _ => ""
                let rawLast := (rawTxt.splitOn ".").getLast? |>.getD ""
                if !origLast.isEmpty && rawLast == origLast then
                  infoEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, replaceLastIdentSegment rawTxt newShort))
      | _ => pure ())
  return applyByteEdits src (← infoEditsRef.get)

def collectUserDeclNames (cmds : Array Syntax) : Array Name := Id.run do
  let mut out : Array Name := #[]
  let mut nsStack : List Name := []
  for cmd in cmds do
    let k := cmd.getKind
    if k == `Lean.Parser.Command.namespace then nsStack := nsStack ++ cmd[1].getId.components
    else if k == `Lean.Parser.Command.section then
      let n := if cmd[2].getArgs.isEmpty then 1 else cmd[2][0].getId.components.length
      nsStack := nsStack ++ List.replicate n Name.anonymous
    else if k == `Lean.Parser.Command.end then
      let n := if cmd[1].getArgs.isEmpty then 1 else cmd[1][0].getId.components.length
      nsStack := nsStack.take (nsStack.length - n)
    else if k == `Lean.Parser.Command.declaration then
      let inner := cmd[1]; let ik := inner.getKind
      if ik == `Lean.Parser.Command.definition || ik == `Lean.Parser.Command.theorem then
        let idStx := inner[1][0]
        let curNs := nsStack.foldl (fun acc n => if n.isAnonymous then acc else acc ++ n) Name.anonymous
        out := out.push (resolveScopedDeclName curNs idStx.getId)
  return out

def runAnonymize (axPath clPath outAxPath outClPath targetName : String) : IO Json := do
  let hasClaim := clPath != "-" && outClPath != "-"
  let initParseEnv ← importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
  let axSrc ← readLeanSource axPath
  let (axEnv, axCmds, axTrees) ← elaborateOnBaseEnv initParseEnv axSrc "ProjectAxioms.lean"
  let mut counter : Nat := 0
  let mut constFullMap : Std.HashMap Name Name := {}
  let mut constShortMap : Std.HashMap Name String := {}
  let mut fieldShortMap : Std.HashMap Name String := {}
  if let some sinfo := getStructureInfo? axEnv `Ctx then
    for fi in sinfo.fieldInfo do
      counter := counter + 1; let z := formatZName counter
      fieldShortMap := fieldShortMap.insert fi.fieldName z
      constShortMap := constShortMap.insert fi.projFn z
      constFullMap := constFullMap.insert fi.projFn (Name.mkStr `Ctx z)
  let tgtNm := Name.mkSimple targetName
  for cn in collectUserDeclNames axCmds do
    if cn != `Ctx && cn != `Gamma && cn != `Γ && cn != tgtNm && !(cn.getRoot == `Ctx) then
      counter := counter + 1; let z := formatZName counter
      constShortMap := constShortMap.insert cn z; constFullMap := constFullMap.insert cn (cn.getPrefix.str z)
  IO.FS.writeFile outAxPath (← collectFileEdits axSrc axCmds axTrees constShortMap fieldShortMap)
  let mut anonClWritten := false
  if hasClaim then
    let clSrc ← readLeanSource clPath
    let (_, clCmds, clTrees) ← elaborateOnBaseEnv axEnv clSrc "Claim.lean"
    for cn in collectUserDeclNames clCmds do
      let isProt := match cn with | .str `Claim s => isReservedClaimShort s | _ => false
      if !isProt then
        counter := counter + 1; let z := formatZName counter
        constShortMap := constShortMap.insert cn z; constFullMap := constFullMap.insert cn (cn.getPrefix.str z)
    IO.FS.writeFile outClPath (← collectFileEdits clSrc clCmds clTrees constShortMap fieldShortMap)
    anonClWritten := true
  return Json.mkObj [
    ("ok", .bool true), ("renamed_count", .num counter), ("claim_anonymized", .bool anonClWritten),
    ("const_map", Json.mkObj (constFullMap.toList.map fun (k, v) => (k.toString, .str v.toString))),
    ("field_map", Json.mkObj (fieldShortMap.toList.map fun (k, v) => (k.toString, .str v)))
  ]

def mapConstName (cmap : Std.HashMap String String) (n : Name) : Name :=
  if let some v := cmap.get? n.toString then (v.splitOn ".").foldl Name.mkStr Name.anonymous
  else match n with
    | .str pref last =>
      if let some vp := cmap.get? pref.toString then Name.mkStr ((vp.splitOn ".").foldl Name.mkStr Name.anonymous) last else n
    | _ => n

def rewriteExprConsts (cmap : Std.HashMap String String) (e : Expr) : Expr :=
  e.replace fun sub => match sub with
    | .const cn lvls => let cn' := mapConstName cmap cn; if cn' == cn then none else some (.const cn' lvls)
    | _ => none

def runVerifyAnonymize (mapJsonPath hasClaimStr : String) : IO Json := do
  let .ok mapJson := Json.parse (← IO.FS.readFile mapJsonPath) | return Json.mkObj [("ok", .bool false), ("error", .str "bad json")]
  let .ok (.obj kvs) := mapJson.getObjVal? "const_map" | return Json.mkObj [("ok", .bool false), ("error", .str "no const_map")]
  let mut cmap : Std.HashMap String String := {}
  for (k, v) in kvs.toList do if let .ok vs := v.getStr? then cmap := cmap.insert k vs
  let hasClaim := hasClaimStr == "1" || hasClaimStr == "true"
  let origEnv ← importModules (if hasClaim then #[{ module := `Init }, { module := `ProjectAxioms }, { module := `Claim }] else #[{ module := `Init }, { module := `ProjectAxioms }]) {} (trustLevel := 0) (loadExts := false)
  let anonEnv ← importModules (if hasClaim then #[{ module := `Init }, { module := `AnonProjectAxioms }, { module := `AnonClaim }] else #[{ module := `Init }, { module := `AnonProjectAxioms }]) {} (trustLevel := 0) (loadExts := false)
  let mut checkedCount : Nat := 0
  for idx in [:origEnv.header.moduleNames.size] do
    let mn := origEnv.header.moduleNames[idx]!
    if mn == `ProjectAxioms || mn == `Claim then
      for ci in origEnv.header.moduleData[idx]!.constants do
        let isAutoSub := !cmap.contains ci.name.toString && ci.name.getPrefix != Name.anonymous && origEnv.contains ci.name.getPrefix
        if !ci.name.isInternal && !isAutoSub then
          let cn' := mapConstName cmap ci.name
          match ci with
          | .defnInfo dv =>
            let some (.defnInfo dv') := anonEnv.find? cn' | return Json.mkObj [("ok", .bool false), ("error", .str s!"missing {cn'}")]
            let mTy := rewriteExprConsts cmap dv.type; let mVal := rewriteExprConsts cmap dv.value
            let eqOk ← runMetaM anonEnv do return ((mTy.eqv dv'.type || (← isDefEq mTy dv'.type)) && (mVal.eqv dv'.value || (← isDefEq mVal dv'.value)))
            if !eqOk then return Json.mkObj [("ok", .bool false), ("error", .str s!"mismatch def {ci.name}")]
            checkedCount := checkedCount + 1
          | .thmInfo tv =>
            let some (.thmInfo tv') := anonEnv.find? cn' | return Json.mkObj [("ok", .bool false), ("error", .str s!"missing {cn'}")]
            let mTy := rewriteExprConsts cmap tv.type
            let eqOk ← runMetaM anonEnv do return (mTy.eqv tv'.type || (← isDefEq mTy tv'.type))
            if !eqOk then return Json.mkObj [("ok", .bool false), ("error", .str s!"mismatch thm {ci.name}")]
            checkedCount := checkedCount + 1
          | _ => pure ()
  return Json.mkObj [("ok", .bool true), ("checked_declarations", .num checkedCount)]

unsafe def enableInitImp : IO Unit := Lean.enableInitializersExecution

@[implemented_by enableInitImp]
opaque enableInit : IO Unit

end KernelMetaAudit

def main (args : List String) : IO UInt32 := do
  KernelMetaAudit.enableInit
  Lean.initSearchPath (← Lean.findSysroot)
  match args with
  | ["--self-check"] =>
    let _ ← Lean.importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
    IO.println (Json.mkObj [("ok", .bool true), ("mode", .str "self-check")]).compress
    return 0
  | ["scan-syntax", axPath, clPath, targetName] =>
    let initEnv ← Lean.importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
    let axRes ← KernelMetaAudit.scanSourceFile initEnv (← KernelMetaAudit.readLeanSource axPath) "ProjectAxioms.lean" true targetName
    if !axRes.ok then
      IO.println (KernelMetaAudit.mkRejectJson (axRes.rejectionCode.getD "FORBIDDEN_SYNTAX") axRes.detail).compress
      return 0
    if clPath != "-" then
      let clRes ← KernelMetaAudit.scanSourceFile initEnv (← KernelMetaAudit.readLeanSource clPath) "Claim.lean" false targetName
      if !clRes.ok then
        IO.println (KernelMetaAudit.mkRejectJson (clRes.rejectionCode.getD "FORBIDDEN_SYNTAX") clRes.detail axRes.echoCtx axRes.echoGamma axRes.echoPhi clRes.echoDelta).compress
        return 0
      IO.println (Json.mkObj [("ok", .bool true), ("rejected", .bool false), ("echoed_definitions", Json.mkObj [("Ctx", .str axRes.echoCtx), ("Gamma", .str axRes.echoGamma), ("phi", .str axRes.echoPhi), ("delta", .str clRes.echoDelta), ("delta_expanded", .str "")])]).compress
      return 0
    else
      IO.println (Json.mkObj [("ok", .bool true), ("rejected", .bool false)]).compress
      return 0
  | ["audit", axPath, clPath, targetName, exemptCsv] =>
    let initParseEnv ← Lean.importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
    IO.println (← KernelMetaAudit.runFullAudit initParseEnv axPath clPath targetName exemptCsv).compress
    return 0
  | ["anonymize", axPath, clPath, outAxPath, outClPath, targetName] =>
    try
      IO.println (← KernelMetaAudit.runAnonymize axPath clPath outAxPath outClPath targetName).compress
      return 0
    catch e =>
      IO.println (Json.mkObj [("ok", .bool false), ("error", .str (toString e))]).compress
      return 1
  | ["verify-anonymize", mapJsonPath, hasClaimStr] =>
    try
      let res ← KernelMetaAudit.runVerifyAnonymize mapJsonPath hasClaimStr
      IO.println res.compress
      return match res.getObjValAs? Bool "ok" with | .ok true => 0 | _ => 1
    catch e =>
      IO.println (Json.mkObj [("ok", .bool false), ("error", .str (toString e))]).compress
      return 1
  | _ =>
    IO.eprintln "Usage: KernelMetaAudit [--self-check | scan-syntax ... | audit ... | anonymize ... | verify-anonymize ...]"
    return 2
