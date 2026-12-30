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
    if !tail.isEmpty && !tail.startsWith "0" && tail.all Char.isDigit then tail.toNat? else none
  else none

def isClaimScopedName (n : Name) : Bool :=
  match n.components with
  | `Claim :: _ :: _ => true
  | _ => false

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
        if isClaimScopedName fullDecl then
          return { ok := false, rejectionCode := some "INVALID_SLOT_SIGNATURE", detail := s!"Claim declaration {fullDecl} forbidden in ProjectAxioms.lean" }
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
      if !(← listContainsDefEq prefixConj cc) then return "INVALID_SLOT_ND_CARRIER"
    return "INVALID_SLOT_SIGNATURE"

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

  let mut newConsts : Std.HashMap Name ConstantInfo := {}; let mut axConsts : Std.HashSet Name := {}
  let mut claimConstNames : Array Name := #[]; let mut claimConstSet : Std.HashSet Name := {}
  let modNames := fullEnv.header.moduleNames; let modData := fullEnv.header.moduleData
  for idx in [:modNames.size] do
    let mname := modNames[idx]!
    if mname == `ProjectAxioms || mname == `Claim then
      for ci in modData[idx]!.constants do
        let cname := ci.name; newConsts := newConsts.insert cname ci
        if mname == `ProjectAxioms then
          axConsts := axConsts.insert cname
          if !cname.isInternal && isClaimScopedName cname then
            return mkRejectJson "INVALID_SLOT_SIGNATURE" s!"{cname} forbidden in ProjectAxioms.lean" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
        if mname == `Claim then
          claimConstNames := claimConstNames.push cname
          claimConstSet := claimConstSet.insert cname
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
      if claimConstSet.contains `Claim.delta then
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
          if short.startsWith "delta_t1_" then
            match isDeltaT1SlotName short with
            | none =>
              return mkRejectJson "INVALID_SLOT_SIGNATURE" s!"invalid {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta
            | some idx =>
              if !hasDelta || idx < 1 || idx > deltaConjCount then
                let rcode := if hasDelta && flattenOverflow then "DELTA_EXPANSION_BOUND_EXCEEDED" else "INVALID_SLOT_SIGNATURE"
                return mkRejectJson rcode s!"invalid {cname}" axScan.echoCtx axScan.echoGamma axScan.echoPhi clScan.echoDelta

      let mkUnivExpected (mkBody : Expr → Expr) : MetaM Expr := withLocalDeclD `c ca.ctxType fun c => mkForallFVars #[c] (mkBody c)
      let mkExistExpected (mkRest : Expr → List Expr) : MetaM Expr := withLocalDeclD `c ca.ctxType fun c => do
        let (nd, _, _) ← ca.buildND c; mkExistsExpr ca.ctxType `c c (mkAndRight (nd :: mkRest c))
      let checkUnivSlot (slotName : Name) (expectedTy : Expr) : MetaM (Except String Bool) := do
        if !claimConstSet.contains slotName then return .ok false
        match fullEnv.find? slotName with
        | none => return .ok false
        | some sinfo =>
          if sinfo.levelParams.length != ca.levelParams.length then return .error "INVALID_SLOT_SIGNATURE"
          return if kernelCheckThm fullEnv (Name.mkSimple s!"__audit_{slotName}") ca.levelParams expectedTy (mkConst slotName ca.ctxLvls)
                 then .ok true else .error "INVALID_SLOT_SIGNATURE"
      let checkExistSlot (slotName : Name) (mkRest : Expr → List Expr) : MetaM (Except String Bool) := do
        if !claimConstSet.contains slotName then return .ok false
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

def formatNameComponent (comp : Name) : String :=
  match comp with
  | .str .anonymous s =>
    if s == "_root_" then "_root_" else (Name.mkSimple s).toString (escape := true)
  | other => other.toString (escape := true)

def replaceLastIdentSegment (identName : Name) (newShort : String) : String :=
  match identName.components.reverse with
  | [] => newShort
  | _ :: revPrefix => String.intercalate "." (revPrefix.reverse.map formatNameComponent ++ [newShort])

def lastNameComponent (n : Name) : Option Name :=
  match n with
  | .str _ s => some (Name.mkSimple s)
  | _ => none

def parseEscapedName (raw : String) : Name := Id.run do
  if raw.isEmpty then return Name.anonymous
  let mut acc : Name := Name.anonymous
  let mut cur : List Char := []
  let mut inQuote := false
  for ch in raw.toList do
    if ch == '«' && !inQuote then
      inQuote := true
    else if ch == '»' && inQuote then
      inQuote := false
    else if ch == '.' && !inQuote then
      acc := Name.mkStr acc (String.ofList cur.reverse)
      cur := []
    else
      cur := ch :: cur
  return Name.mkStr acc (String.ofList cur.reverse)

def isPlainIdentChar (ch : Char) : Bool :=
  !ch.isWhitespace && ch != '.' && ch != '«' && ch != '»' && ch != '(' && ch != ')'
    && ch != '[' && ch != ']' && ch != '{' && ch != '}' && ch != '@' && ch != ',' && ch != ';' && ch != ':'

partial def parsePureIdentSegs (cs : List Char) (acc : List String) : Option (List String) :=
  match cs with
  | [] => some acc.reverse
  | '«' :: rest =>
    let inner := rest.takeWhile (fun c => c != '»' && c != '\n' && c != '\r')
    if inner.isEmpty then none
    else match rest.drop inner.length with
      | '»' :: [] => some ((String.ofList inner) :: acc).reverse
      | '»' :: '.' :: tail => if tail.isEmpty then none else parsePureIdentSegs tail ((String.ofList inner) :: acc)
      | _ => none
  | _ =>
    let seg := cs.takeWhile isPlainIdentChar
    if seg.isEmpty then none
    else match cs.drop seg.length with
      | [] => some ((String.ofList seg) :: acc).reverse
      | '.' :: tail => if tail.isEmpty then none else parsePureIdentSegs tail ((String.ofList seg) :: acc)
      | _ => none

def parsePureIdentPath (raw : String) : Option Name :=
  if raw.isEmpty then none
  else match parsePureIdentSegs raw.toList [] with
    | some segs => if segs.isEmpty then none else some (segs.foldl Name.mkStr Name.anonymous)
    | none => none
def stripGuillemets (s : String) : String :=
  if s.startsWith "«" && s.endsWith "»" && s.utf8ByteSize > 4 then
    String.Pos.Raw.extract s ⟨2⟩ ⟨s.utf8ByteSize - 2⟩
  else s

partial def collectShorthandFieldSpans (stx : Syntax) (acc : Std.HashSet (Nat × Nat)) : Std.HashSet (Nat × Nat) :=
  let acc' :=
    if stx.getKind == `Lean.Parser.Term.structInstField && stx[1].getArgs.isEmpty then
      let lval := if stx[0].getKind == `Lean.Parser.Term.structInstLVal then stx[0][0] else stx[0]
      match lval.getPos? (canonicalOnly := false), lval.getTailPos? (canonicalOnly := false) with
      | some b, some e => acc.insert (b.byteIdx, e.byteIdx)
      | _, _ => acc
    else acc
  match stx with
  | .node _ _ args => args.foldl (fun a c => collectShorthandFieldSpans c a) acc'
  | _ => acc'

partial def collectParamBinderNames (stx : Syntax) (acc : Std.HashSet Name) (inAscr : Bool := false) : Std.HashSet Name :=
  match stx with
  | .ident _ _ id _ => acc.insert id
  | .node _ k args =>
    if k == `Lean.Parser.Term.explicitBinder || k == `Lean.Parser.Term.implicitBinder
       || k == `Lean.Parser.Term.strictImplicitBinder then
      if _ : 1 < args.size then collectParamBinderNames args[1]! acc else acc
    else if k == `Lean.Parser.Term.instBinder then
      if _ : 1 < args.size then
        let optId := args[1]!
        if optId.getNumArgs > 0 then collectParamBinderNames optId[0] acc else acc
      else acc
    else if !inAscr && k == `Lean.Parser.Term.paren then
      if _ : 1 < args.size then collectParamBinderNames args[1]! acc else acc
    else if !inAscr && k == `Lean.Parser.Term.typeAscription then
      if _ : 1 < args.size then collectParamBinderNames args[1]! acc true else acc
    else if inAscr && k == `Lean.Parser.Term.app && args.size >= 2 then
      collectParamBinderNames args[1]! (collectParamBinderNames args[0]! acc true) true
    else if k == nullKind || k == `Lean.binderIdent || k == `Lean.Parser.Term.binderIdent then
      args.foldl (fun a c => collectParamBinderNames c a inAscr) acc
    else acc
  | _ => acc

partial def collectDepArrowBinderNames (stx : Syntax) (acc : Std.HashSet Name) : Std.HashSet Name :=
  match stx with
  | .node _ k args =>
    if k == `Lean.Parser.Term.typeSpec || k == `Lean.Parser.Term.paren then
      if _ : 1 < args.size then collectDepArrowBinderNames args[1]! acc else acc
    else if k == `Lean.Parser.Term.depArrow then
      let acc1 := if _ : 0 < args.size then collectParamBinderNames args[0]! acc else acc
      if _ : 2 < args.size then collectDepArrowBinderNames args[2]! acc1 else acc1
    else if k == nullKind then
      args.foldl (fun a c => collectDepArrowBinderNames c a) acc
    else acc
  | _ => acc

partial def collectParamBinderList (stx : Syntax) (acc : Array Name) (inAscr : Bool := false) : Array Name :=
  match stx with
  | .ident _ _ id _ => acc.push id
  | .node _ k args =>
    if k == `Lean.Parser.Term.hole then acc.push Name.anonymous
    else if k == `Lean.Parser.Term.explicitBinder || k == `Lean.Parser.Term.implicitBinder
         || k == `Lean.Parser.Term.strictImplicitBinder then
      if _ : 1 < args.size then collectParamBinderList args[1]! acc else acc
    else if k == `Lean.Parser.Term.instBinder then
      if _ : 1 < args.size then
        let optId := args[1]!
        if optId.getNumArgs > 0 then collectParamBinderList optId[0] acc else acc.push Name.anonymous
      else acc.push Name.anonymous
    else if !inAscr && k == `Lean.Parser.Term.paren then
      if args.size == 3 then collectParamBinderList args[1]! acc else acc
    else if !inAscr && k == `Lean.Parser.Term.typeAscription then
      if _ : 1 < args.size then collectParamBinderList args[1]! acc true else acc
    else if inAscr && k == `Lean.Parser.Term.app && args.size >= 2 then
      collectParamBinderList args[1]! (collectParamBinderList args[0]! acc true) true
    else if k == `Lean.binderIdent || k == `Lean.Parser.Term.binderIdent then
      if args.isEmpty then acc.push Name.anonymous
      else args.foldl (fun a c => collectParamBinderList c a inAscr) acc
    else if k == nullKind then
      args.foldl (fun a c => collectParamBinderList c a inAscr) acc
    else acc
  | _ => acc

partial def collectDepArrowBinderList (stx : Syntax) (acc : Array Name) : Array Name :=
  match stx with
  | .node _ k args =>
    if k == `Lean.Parser.Term.typeSpec || k == `Lean.Parser.Term.paren then
      if _ : 1 < args.size then collectDepArrowBinderList args[1]! acc else acc
    else if k == `Lean.Parser.Term.depArrow then
      let acc1 := if _ : 0 < args.size then collectParamBinderList args[0]! acc else acc
      if _ : 2 < args.size then collectDepArrowBinderList args[2]! acc1 else acc1
    else if k == `Lean.Parser.Term.arrow then
      if _ : 2 < args.size then collectDepArrowBinderList args[2]! (acc.push Name.anonymous) else acc
    else if k == nullKind then
      args.foldl (fun a c => collectDepArrowBinderList c a) acc
    else acc
  | _ => acc

partial def isPureHoleTypeSyntax (stx : Syntax) : Bool :=
  let k := stx.getKind
  if k == `Lean.Parser.Term.hole || k == `Lean.Parser.Term.syntheticHole then true
  else if (k == `Lean.Parser.Term.typeSpec || k == `Lean.Parser.Term.paren) && stx.getNumArgs > 1 then
    isPureHoleTypeSyntax stx[1]
  else if k == nullKind && stx.getNumArgs == 1 then
    isPureHoleTypeSyntax stx[0]
  else false

partial def isDepArrowTailHoleSyntax (stx : Syntax) : Bool :=
  if isPureHoleTypeSyntax stx then true
  else
    let k := stx.getKind
    if (k == `Lean.Parser.Term.typeSpec || k == `Lean.Parser.Term.paren) && stx.getNumArgs > 1 then
      isDepArrowTailHoleSyntax stx[1]
    else if k == nullKind && stx.getNumArgs == 1 then
      isDepArrowTailHoleSyntax stx[0]
    else if (k == `Lean.Parser.Term.depArrow || k == `Lean.Parser.Term.arrow) && stx.getNumArgs > 2 then
      isDepArrowTailHoleSyntax stx[2]
    else false

def isExplicitTypeBlocking (tyStx : Syntax) : Bool :=
  !isPureHoleTypeSyntax tyStx || !(collectDepArrowBinderNames tyStx {}).isEmpty

def isIdHeadName (nm : Name) : Bool := nm == `id || nm == ``id || nm == `_root_.id
def isCondHeadName (nm : Name) : Bool := nm == `cond || nm == ``cond || nm == `_root_.cond
def isIteHeadName (nm : Name) : Bool :=
  nm == `ite || nm == ``ite || nm == `_root_.ite || nm == `dite || nm == ``dite || nm == `_root_.dite

def splitAppLikeSyntax? (stx : Syntax) : Option (Syntax × Array Syntax) :=
  let k := stx.getKind; let args := stx.getArgs
  if k == `Lean.Parser.Term.app && args.size >= 2 then some (args[0]!, args[1]!.getArgs)
  else if (k == `«term_<|_» || k == `«term_$__») && args.size >= 3 then some (args[0]!, #[args[2]!])
  else if k == `«term_|>_» && args.size >= 3 then some (args[2]!, #[args[0]!])
  else none

mutual
partial def peelIdApp? (hd : Name) (isAt : Bool) (as : Array Syntax) (i0 : Nat := 0) : Option ((Name × Bool) ⊕ Syntax) :=
  if i0 >= as.size then some (.inl (hd, isAt))
  else if isAt then
    let a := as[i0]!
    if a.getKind == `Lean.Parser.Term.namedArgument && a.getNumArgs >= 4 then
      if a[1].getId == `α && !isExplicitTypeBlocking a[3] then peelIdApp? hd false as (i0 + 1) else none
    else if a.getKind == `Lean.Parser.Term.ellipsis || isExplicitTypeBlocking a then none
    else peelIdApp? hd false as (i0 + 1)
  else Id.run do
    let mut v? : Option Syntax := none; let mut nxt := as.size
    for i in [i0:as.size] do
      let a := as[i]!
      if a.getKind == `Lean.Parser.Term.namedArgument && a.getNumArgs >= 4 then
        if a[1].getId == `α then
          if isExplicitTypeBlocking a[3] then return none
        else if a[1].getId == `a && v?.isNone then v? := some a[3]
        else if v?.isSome then
          nxt := i; break
      else if v?.isNone then
        if a.getKind == `Lean.Parser.Term.ellipsis then return none
        v? := some a
      else
        nxt := i; break
    return match v? with
      | none => some (.inl (hd, false))
      | some v => match unwrapFnHeadIdent? v with
        | some (vn, va) => if isIdHeadName vn then peelIdApp? vn va as nxt else some (.inr v)
        | none => some (.inr v)

partial def unwrapFnHeadIdent? (stx : Syntax) : Option (Name × Bool) :=
  match stx with
  | .ident _ _ id _ => some (id, false)
  | .node _ k args =>
    if k == `Lean.Parser.Term.paren && args.size == 3 then unwrapFnHeadIdent? args[1]!
    else if k == `Lean.Parser.Term.typeAscription && args.size > 1 then
      if args.size > 3 && !args[3]!.getArgs.isEmpty && isExplicitTypeBlocking args[3]! then none
      else unwrapFnHeadIdent? args[1]!
    else if k == `Lean.Parser.Term.explicit && args.size > 1 then
      let u := args[1]!
      let direct := u.isIdent || (u.getKind == `Lean.Parser.Term.paren && u.getNumArgs == 3 && u[1].isIdent)
      (unwrapFnHeadIdent? u).map fun (id, isAt) => (id, isAt || direct)
    else match splitAppLikeSyntax? stx with
      | some (fnStx, appArgs) =>
        match unwrapFnHeadIdent? fnStx with
        | some (hd, isAt) =>
          if isIdHeadName hd then match peelIdApp? hd isAt appArgs with | some (.inl r) => some r | _ => none
          else none
        | none => none
      | none => none
  | _ => none
end

partial def countSimpleFunBinders? (stx : Syntax) (inAscr : Bool := false) : Option Nat :=
  match stx with
  | .ident _ _ id _ => if !inAscr || id.isAtomic then some 1 else none
  | .node _ k args =>
    if k == `Lean.Parser.Term.hole || k == `Lean.binderIdent || k == `Lean.Parser.Term.instBinder then some 1
    else if k == `Lean.Parser.Term.explicitBinder || k == `Lean.Parser.Term.implicitBinder
         || k == `Lean.Parser.Term.strictImplicitBinder then
      if _ : 1 < args.size then countSimpleFunBinders? args[1]! else none
    else if !inAscr && k == `Lean.Parser.Term.paren then
      if args.size == 3 then countSimpleFunBinders? args[1]! else none
    else if !inAscr && k == `Lean.Parser.Term.typeAscription then
      if _ : 1 < args.size then countSimpleFunBinders? args[1]! true else none
    else if inAscr && k == `Lean.Parser.Term.app && args.size >= 2 then
      match countSimpleFunBinders? args[0]! true, countSimpleFunBinders? args[1]! true with
      | some a, some b => some (a + b)
      | _, _ => none
    else if k == nullKind then
      args.foldlM (fun acc c => (countSimpleFunBinders? c inAscr).map (acc + ·)) 0
    else none
  | _ => none

inductive SpinePlan where
  | leaf (userLams : Nat)
  | letBind (valPlan bodyPlan : SpinePlan)
  | branch2 (isCond depIf : Bool) (remSlots : Array Name) (leftPlan rightPlan : SpinePlan) (secondFirst : Bool := false)

def spinePlanHasUserLams : SpinePlan → Bool
  | .leaf n => n > 0
  | .letBind v b => spinePlanHasUserLams v || spinePlanHasUserLams b
  | .branch2 _ _ _ l r _ => spinePlanHasUserLams l || spinePlanHasUserLams r

def stepBranchPlan (recFn : Syntax → Option SpinePlan) (isC depIf : Bool) (remSlots : Array Name)
    (pL pR : SpinePlan) (secFirst : Bool) (appArgs : Array Syntax) : Option SpinePlan := Id.run do
  let nmL := if isC then `x else `t; let nmR := if isC then `y else `e
  let mut filled : Array (Option Syntax) := Array.replicate remSlots.size none
  let mut posArgs : Array Syntax := #[]
  for a in appArgs do
    if a.getKind == `Lean.Parser.Term.namedArgument && a.getNumArgs >= 4 then
      let argNm := a[1].getId; let argVal := a[3]
      if argNm == `α && isExplicitTypeBlocking argVal then return none
      if let some idx := remSlots.findIdx? (· == argNm) then
        filled := filled.set! idx (some argVal)
    else if a.getKind != `Lean.Parser.Term.ellipsis then
      posArgs := posArgs.push a
  let mut pIdx := 0
  for i in [:remSlots.size] do
    if filled[i]!.isNone && pIdx < posArgs.size then
      filled := filled.set! i (some posArgs[pIdx]!); pIdx := pIdx + 1
  let mut nextRem : Array Name := #[]; let mut nextL := pL; let mut nextR := pR
  for i in [:remSlots.size] do
    let snm := remSlots[i]!
    match filled[i]! with
    | none => nextRem := nextRem.push snm
    | some valStx =>
      if snm == `α && isExplicitTypeBlocking valStx then return none
      if snm == nmL then
        match recFn valStx with | some p => nextL := p | none => return none
      else if snm == nmR then
        match recFn valStx with | some p => nextR := p | none => return none
  return some (.branch2 isC depIf nextRem nextL nextR (secFirst || (nextRem.contains nmL && !nextRem.contains nmR)))

mutual
partial def fnSpineMentionsIdent (stx : Syntax) (target : Name) : Bool :=
  match stx with
  | .ident _ _ id _ => id == target
  | .node _ k args =>
    if k == `Lean.Parser.Term.paren && args.size == 3 then fnSpineMentionsIdent args[1]! target
    else if k == `Lean.Parser.Term.typeAscription && args.size > 1 then fnSpineMentionsIdent args[1]! target
    else if k == `Lean.Parser.Term.show && args.size > 2 then fnSpineMentionsIdent args[2]! target
    else if k == `Lean.Parser.Term.fromTerm && args.size > 1 then fnSpineMentionsIdent args[1]! target
    else if k == `Lean.Parser.Term.explicit && args.size > 1 then fnSpineMentionsIdent args[1]! target
    else if let some (fnStx, appArgs) := splitAppLikeSyntax? stx then
      if fnSpineMentionsIdent fnStx target then true
      else if !appArgs.any (fnSpineMentionsIdent · target) then false
      else match unwrapFnHeadIdent? fnStx with
        | some (hdNm, _) => isIdHeadName hdNm || isCondHeadName hdNm || isIteHeadName hdNm
        | none =>
          match analyzeAppFnSpine fnStx false true with
          | some (.branch2 _ _ rem _ _ _) => !rem.isEmpty
          | _ => false
    else if (k == `termIfThenElse || k == `boolIfThenElse) && args.size >= 6 then
      fnSpineMentionsIdent args[3]! target || fnSpineMentionsIdent args[5]! target
    else if k == `termDepIfThenElse && args.size >= 8 then
      fnSpineMentionsIdent args[5]! target || fnSpineMentionsIdent args[7]! target
    else if k == `Lean.Parser.Term.namedArgument && args.size >= 4 then
      fnSpineMentionsIdent args[3]! target
    else if (k == `Lean.Parser.Term.let || k == `Lean.Parser.Term.have) && args.size >= 5 then
      let decl := if args[2]!.getKind == `Lean.Parser.Term.letDecl && args[2]!.getNumArgs > 0 then args[2]![0] else args[2]!
      let body := args[4]!
      if (decl.getKind == `Lean.Parser.Term.letIdDecl || decl.getKind == `Lean.Parser.Term.haveIdDecl) && decl.getNumArgs >= 5 then
        let idNode := if decl[0].getKind == `Lean.Parser.Term.letId && decl[0].getNumArgs > 0 then decl[0][0] else decl[0]
        let boundNm := if idNode.isIdent && !idNode.getId.isAnonymous then idNode.getId else `this
        if boundNm == target then
          fnSpineMentionsIdent body boundNm && fnSpineMentionsIdent decl[4] target
        else
          fnSpineMentionsIdent body target || (fnSpineMentionsIdent body boundNm && fnSpineMentionsIdent decl[4] target)
      else args.any (fnSpineMentionsIdent · target)
    else args.any (fnSpineMentionsIdent · target)
  | _ => false

partial def analyzeAppFnSpine (stx : Syntax) (directCtorHead : Bool := false) (hasExactFnExpr : Bool := false) : Option SpinePlan :=
  match stx with
  | .ident _ _ _ _ => some (.leaf 0)
  | .atom _ _ | .missing => none
  | .node _ k args =>
    if k == `Lean.Parser.Term.dotIdent then
      if args.size > 1 && args[1]!.isIdent then some (.leaf 0) else none
    else if k == `Lean.Parser.Term.proj then
      if args.size > 0 && !spinePlanHasUserLams ((analyzeAppFnSpine args[0]! false hasExactFnExpr).getD (.leaf 1)) then
        (analyzeAppFnSpine args[0]! false hasExactFnExpr).map (fun _ => .leaf 0)
      else none
    else if k == `Lean.Parser.Term.fun then
      if !hasExactFnExpr || args.size <= 1 then none
      else
        let bf := args[1]!
        if bf.getKind != `Lean.Parser.Term.basicFun || bf.getNumArgs <= 3 || !bf[1].getArgs.isEmpty then none
        else match countSimpleFunBinders? bf[0], analyzeAppFnSpine bf[3] false hasExactFnExpr with
          | some nb, some (.leaf inner) => some (.leaf (nb + inner))
          | _, _ => none
    else if k == `Lean.Parser.Term.paren then
      if args.size == 3 then analyzeAppFnSpine args[1]! directCtorHead hasExactFnExpr else none
    else if k == `Lean.Parser.Term.typeAscription then
      if args.size > 3 && !args[3]!.getArgs.isEmpty && !directCtorHead && isExplicitTypeBlocking args[3]! then none
      else if args.size > 1 then analyzeAppFnSpine args[1]! directCtorHead hasExactFnExpr else none
    else if k == `Lean.Parser.Term.show then
      if args.size > 1 && isExplicitTypeBlocking args[1]! then none
      else if args.size > 2 then analyzeAppFnSpine args[2]! false hasExactFnExpr else none
    else if k == `Lean.Parser.Term.fromTerm then
      if args.size > 1 then analyzeAppFnSpine args[1]! false hasExactFnExpr else none
    else if k == `Lean.Parser.Term.explicit then
      if args.size > 1 then analyzeAppFnSpine args[1]! directCtorHead hasExactFnExpr else none
    else if let some (fnStx, appArgs) := splitAppLikeSyntax? stx then
      match analyzeAppFnSpine fnStx directCtorHead hasExactFnExpr with
      | none => none
      | some fnPlan =>
        let blockNamed := spinePlanHasUserLams fnPlan &&
          appArgs.any (fun a => a.getKind == `Lean.Parser.Term.namedArgument || a.getKind == `Lean.Parser.Term.ellipsis)
        match fnPlan with
        | .branch2 isC depIf rem pL pR secFirst =>
          if !rem.isEmpty then
            stepBranchPlan (analyzeAppFnSpine · false hasExactFnExpr) isC depIf rem pL pR secFirst appArgs
          else if blockNamed then none else some fnPlan
        | _ =>
          if blockNamed then none
          else match unwrapFnHeadIdent? fnStx with
            | some (hdNm, isAt) =>
              if isIdHeadName hdNm then
                match peelIdApp? hdNm isAt appArgs with
                | none => none
                | some (.inl _) => some (.leaf 0)
                | some (.inr v) => analyzeAppFnSpine v false hasExactFnExpr
              else if isCondHeadName hdNm || isIteHeadName hdNm then
                let isC := isCondHeadName hdNm
                let initSlots := if isAt then (if isC then #[`α, `c, `x, `y] else #[`α, `c, `h, `t, `e])
                  else (if isC then #[`c, `x, `y] else #[`c, `t, `e])
                stepBranchPlan (analyzeAppFnSpine · false hasExactFnExpr) isC false initSlots (.leaf 0) (.leaf 0) false appArgs
              else some fnPlan
            | none => some fnPlan
    else if (k == `termIfThenElse || k == `boolIfThenElse) && args.size >= 6 then
      match analyzeAppFnSpine args[3]! false hasExactFnExpr, analyzeAppFnSpine args[5]! false hasExactFnExpr with
      | some pT, some pE => some (.branch2 false false #[] pT pE)
      | _, _ => none
    else if k == `termDepIfThenElse && args.size >= 8 then
      match analyzeAppFnSpine args[5]! false hasExactFnExpr, analyzeAppFnSpine args[7]! false hasExactFnExpr with
      | some pT, some pE => some (.branch2 false true #[] pT pE)
      | _, _ => none
    else if (k == `Lean.Parser.Term.let || k == `Lean.Parser.Term.have) && args.size >= 5 then
      let decl := if args[2]!.getKind == `Lean.Parser.Term.letDecl && args[2]!.getNumArgs > 0 then args[2]![0] else args[2]!
      let body := args[4]!
      if (decl.getKind == `Lean.Parser.Term.letIdDecl || decl.getKind == `Lean.Parser.Term.haveIdDecl) && decl.getNumArgs >= 5 then
        let idNode := if decl[0].getKind == `Lean.Parser.Term.letId && decl[0].getNumArgs > 0 then decl[0][0] else decl[0]
        let boundNm := if idNode.isIdent && !idNode.getId.isAnonymous then idNode.getId else `this
        if fnSpineMentionsIdent body boundNm then
          if (!decl[2].getArgs.isEmpty && isExplicitTypeBlocking decl[2]) || !decl[1].getArgs.isEmpty then none
          else match analyzeAppFnSpine decl[4] false hasExactFnExpr, analyzeAppFnSpine body false hasExactFnExpr with
            | some vp, some bp => some (.letBind vp bp)
            | _, _ => none
        else
          (analyzeAppFnSpine body directCtorHead hasExactFnExpr).map (fun bp => .letBind (.leaf 0) bp)
      else none
    else none
end

partial def collectTopFunBinderNames (stx : Syntax) (acc : Std.HashSet Name) : Std.HashSet Name :=
  match stx with
  | .node _ k args =>
    if k == `Lean.Parser.Term.paren then
      if _ : 1 < args.size then collectTopFunBinderNames args[1]! acc else acc
    else if k == `Lean.Parser.Term.fun then
      if _ : 1 < args.size then
        let bf := args[1]!
        let acc1 := if bf.getNumArgs > 0 then collectParamBinderNames bf[0] acc else acc
        if bf.getNumArgs > 3 then collectTopFunBinderNames bf[3] acc1 else acc1
      else acc
    else acc
  | _ => acc

partial def countLeadingLams (e : Expr) : Nat :=
  match e.consumeMData with
  | .lam _ _ body _ => 1 + countLeadingLams body
  | _ => 0

structure AliasBindMeta where
  blockedAll : Bool := false
  overridden : Std.HashSet Name := {}
  explicitBinderCount : Nat := 0
  depArrowPrefix : Array Name := #[]
  headerLamCount? : Option Nat := none
  rhsPlan? : Option SpinePlan := none
  rhsSpan? : Option (Nat × Nat) := none
  rhsKey? : Option (Nat × Nat × SyntaxNodeKind) := none

def mkAliasBindMeta (bindersNode optTypeNode rhsNode : Syntax) (trackRhsSpan : Bool := false)
    (headerLamCount? : Option Nat := none) : AliasBindMeta :=
  let hasExplicitType := !optTypeNode.getArgs.isEmpty
  let rplan? := if rhsNode == Syntax.missing then some (.leaf 0) else analyzeAppFnSpine rhsNode false true
  let blocked := (hasExplicitType && !isDepArrowTailHoleSyntax optTypeNode) || (rhsNode != Syntax.missing && rplan?.isNone)
  let explicitList := collectParamBinderList bindersNode #[]
  let ov0 := collectParamBinderNames bindersNode {}
  let depPrefix := if hasExplicitType then collectDepArrowBinderList optTypeNode #[] else #[]
  let depOv := if hasExplicitType then collectDepArrowBinderNames optTypeNode {} else {}
  let ov2 := collectTopFunBinderNames rhsNode (depOv.toList.foldl (fun a n => a.insert n) ov0)
  let rspan0 := match rhsNode.getPos? (canonicalOnly := false), rhsNode.getTailPos? (canonicalOnly := false) with
    | some b, some e => some (b.byteIdx, e.byteIdx)
    | _, _ => none
  { blockedAll := blocked, overridden := ov2, explicitBinderCount := explicitList.size,
    depArrowPrefix := depPrefix, headerLamCount? := headerLamCount?, rhsPlan? := rplan?,
    rhsSpan? := if trackRhsSpan then rspan0 else none,
    rhsKey? := rspan0.map fun (b, e) => (b, e, rhsNode.getKind) }

def collectSpanKindExprs (trees : PersistentArray InfoTree) : IO (Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr) := do
  let ref ← IO.mkRef ({} : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr)
  for tree in trees do
    tree.visitM' (postNode := fun _ info _ => do
      if let .ofTermInfo ti := info then
        if !ti.isBinder then
          if let (some b, some e) := (ti.stx.getPos? (canonicalOnly := false), ti.stx.getTailPos? (canonicalOnly := false)) then
            ref.modify (fun m => m.insert (b.byteIdx, e.byteIdx, ti.stx.getKind) ti.expr))
  ref.get

partial def collectLetIdAliasSpans (stx : Syntax)
    (acc : Std.HashMap (Nat × Nat) AliasBindMeta × Std.HashSet (Nat × Nat))
    : Std.HashMap (Nat × Nat) AliasBindMeta × Std.HashSet (Nat × Nat) :=
  let acc' :=
    if (stx.getKind == `Lean.Parser.Term.letIdDecl || stx.getKind == `Lean.Parser.Term.haveIdDecl) && stx.getNumArgs >= 5 then
      let idNode := if stx[0].getKind == `Lean.Parser.Term.letId && stx[0].getNumArgs > 0 then stx[0][0] else stx[0]
      match idNode.getPos? (canonicalOnly := false), idNode.getTailPos? (canonicalOnly := false) with
      | some b, some e =>
        let mt := mkAliasBindMeta stx[1] stx[2] stx[4] true
        let m1 := acc.1.insert (b.byteIdx, e.byteIdx) mt
        let s1 := match mt.rhsSpan? with | some rs => acc.2.insert rs | none => acc.2
        (m1, s1)
      | _, _ => acc
    else acc
  match stx with
  | .node _ _ args => args.foldl (fun a c => collectLetIdAliasSpans c a) acc'
  | _ => acc'

def collectConstAliasMeta (cmds : Array Syntax) (init : Std.HashMap Name AliasBindMeta := {})
    (env? : Option Environment := none) (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr := {})
    : Std.HashMap Name AliasBindMeta := Id.run do
  let mut out := init; let mut nsStack : List Name := []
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
      if (ik == `Lean.Parser.Command.definition || ik == `Lean.Parser.Command.abbrev
          || ik == `Lean.Parser.Command.instance) && inner.getNumArgs >= 4 then
        let curNs := nsStack.foldl (fun acc n => if n.isAnonymous then acc else acc ++ n) Name.anonymous
        let fullNm := resolveScopedDeclName curNs (getDeclShortName inner)
        let sig := inner[2]; let dval := inner[3]
        let bindersNode := if sig.getNumArgs > 0 then sig[0] else Syntax.missing
        let optTypeNode := if sig.getNumArgs > 1 then sig[1] else Syntax.missing
        let rhsNode := if dval.getKind == `Lean.Parser.Command.declValSimple && dval.getNumArgs > 1 then dval[1] else Syntax.missing
        let hlam? :=
          match env?.bind (·.find? fullNm), rhsNode.getPos? (canonicalOnly := false), rhsNode.getTailPos? (canonicalOnly := false) with
          | some (.defnInfo dv), some b, some e =>
            (spanKindExprs.get? (b.byteIdx, e.byteIdx, rhsNode.getKind)).map fun re => countLeadingLams dv.value - countLeadingLams re
          | _, _, _ => none
        out := out.insert fullNm (mkAliasBindMeta bindersNode optTypeNode rhsNode false hlam?)
  return out

structure CtxMkBindSig where
  params : Array (Name × Bool)
  overridden : Std.HashSet Name := {}
  etaFieldTags : Std.HashSet FVarId := {}
  userConsumedTags : Std.HashSet FVarId := {}

def isEtaTagFVar (fid : FVarId) : Bool :=
  match fid.name with
  | .num `_cae_eta _ => true
  | _ => false

def sameCtxMkBindSig (a b : CtxMkBindSig) : Bool :=
  a.params == b.params && a.overridden.size == b.overridden.size
    && a.overridden.toList.all b.overridden.contains

def applyCtxMkSigArgs (sig : CtxMkBindSig) (n : Nat) : Option CtxMkBindSig :=
  if n <= sig.params.size then
    some { sig with params := sig.params.extract n sig.params.size }
  else none

def applyCtxMkSigExprArgs (sig : CtxMkBindSig) (args : Array Expr) : Option CtxMkBindSig :=
  if args.size <= sig.params.size then Id.run do
    let mut ftags := sig.etaFieldTags; let mut utags := sig.userConsumedTags
    for idx in [:args.size] do
      if let .fvar fid := args[idx]!.consumeMData then
        if isEtaTagFVar fid then
          if (sig.params[idx]!).2 then ftags := ftags.insert fid else utags := utags.insert fid
    return some { sig with params := sig.params.extract args.size sig.params.size, etaFieldTags := ftags, userConsumedTags := utags }
  else none

def applyAliasMetaToSig (sig : CtxMkBindSig) (mt : AliasBindMeta) (ulamKnown : Bool) : CtxMkBindSig := Id.run do
  let mut params' := sig.params
  for idx in [:mt.depArrowPrefix.size] do
    let pos := mt.explicitBinderCount + idx
    if pos < params'.size then
      let dnm := mt.depArrowPrefix[idx]!
      params' := params'.set! pos (dnm, false)
  if !ulamKnown then
    params' := params'.map fun (nm, isField) =>
      if mt.overridden.contains nm then (nm, false) else (nm, isField)
  let ov := mt.overridden.toList.foldl (fun a n => a.insert n) sig.overridden
  return { sig with params := params', overridden := ov }

def userLamMData : MData := KVMap.empty.insert `_cae_ulam (.ofBool true)
def branchSecondFirstMData : MData := KVMap.empty.insert `_cae_b2first (.ofBool true)

partial def peelUserLamMData (e : Expr) : Expr × Bool × Bool :=
  match e with
  | .mdata md inner =>
    let (core, marked, b2) := peelUserLamMData inner
    (core, marked || md.getBool `_cae_ulam false, b2 || md.getBool `_cae_b2first false)
  | other => (other, false, false)

def unwrapIdApp? (e : Expr) : Option Expr :=
  let args := e.getAppArgs
  if (peelUserLamMData e.getAppFn).1.isConstOf ``id && args.size >= 2 then
    some ((args.extract 2 args.size).foldl mkApp args[1]!)
  else none

partial def markLeadingUserLams : Nat → Expr → Expr
  | 0, e => e
  | n + 1, .mdata md inner => .mdata md (markLeadingUserLams (n + 1) inner)
  | n + 1, .lam nm dom body bi =>
    .mdata userLamMData (.lam nm dom (markLeadingUserLams n body) bi)
  | n + 1, .letE nm ty val body nonDep =>
    .letE nm ty val (markLeadingUserLams (n + 1) body) nonDep
  | n + 1, e =>
    match unwrapIdApp? e with
    | some u => markLeadingUserLams (n + 1) u
    | none =>
      let args := e.getAppArgs
      if args.isEmpty then e else args.foldl mkApp (markLeadingUserLams (n + 1) e.getAppFn)

partial def applySpinePlan (plan : SpinePlan) (e : Expr) : Expr :=
  match plan with
  | .leaf k => markLeadingUserLams k e
  | .letBind vp bp =>
    let (core, _, _) := peelUserLamMData e
    match core with
    | .letE _ _ val body _ =>
      applySpinePlan bp (body.instantiate1 (applySpinePlan vp val))
    | _ =>
      let fn := core.getAppFn; let args := core.getAppArgs
      match (peelUserLamMData fn).1 with
      | .letE _ _ val body _ =>
        args.foldl mkApp (applySpinePlan bp (body.instantiate1 (applySpinePlan vp val)))
      | _ => match unwrapIdApp? core with | some u => applySpinePlan (.letBind vp bp) u | none => e
  | .branch2 isC depIf rem p1 p2 secondFirst =>
    let plan := .branch2 isC depIf rem p1 p2 secondFirst
    let wrapB2 (ex : Expr) : Expr := if secondFirst then .mdata branchSecondFirstMData ex else ex
    let (core, topMarked, _) := peelUserLamMData e
    match core with
    | .lam nm dom body bi =>
      if topMarked then e else .lam nm dom (applySpinePlan plan body) bi
    | _ =>
      let fn := core.getAppFn; let args := core.getAppArgs
      let (fnCore, fnMarked, _) := peelUserLamMData fn
      match fnCore with
      | .lam _ _ body _ =>
        if fnMarked || args.isEmpty then e
        else applySpinePlan plan ((args.extract 1 args.size).foldl mkApp (body.instantiate1 args[0]!))
      | _ =>
        if let some u := unwrapIdApp? core then applySpinePlan plan u
        else if fnCore.isConstOf ``cond && args.size >= 4 then
          ((args.set! 2 (applySpinePlan p1 args[2]!)).set! 3 (applySpinePlan p2 args[3]!)).foldl mkApp (wrapB2 fn)
        else if fnCore.isConstOf ``ite && args.size >= 5 then
          ((args.set! 3 (applySpinePlan p1 args[3]!)).set! 4 (applySpinePlan p2 args[4]!)).foldl mkApp (wrapB2 fn)
        else if fnCore.isConstOf ``dite && args.size >= 5 then
          let liftDep (p : SpinePlan) (br : Expr) : Expr :=
            if !depIf then applySpinePlan p br
            else match br.consumeMData with
              | .lam nm dom body bi => .lam nm dom (applySpinePlan p body) bi
              | _ => br
          ((args.set! 3 (liftDep p1 args[3]!)).set! 4 (liftDep p2 args[4]!)).foldl mkApp (wrapB2 fn)
        else e

partial def applyHeaderAndRhsPlan : Nat → SpinePlan → Expr → Expr
  | 0, plan, e => applySpinePlan plan e
  | n + 1, plan, .mdata md inner => .mdata md (applyHeaderAndRhsPlan (n + 1) plan inner)
  | n + 1, plan, .lam nm dom body bi =>
    .mdata userLamMData (.lam nm dom (applyHeaderAndRhsPlan n plan body) bi)
  | _, plan, e => applySpinePlan plan e

partial def stripLeadingLams (e : Expr) : Expr :=
  match e.consumeMData with
  | .lam _ _ body _ => stripLeadingLams body
  | other => other

def getCtxMkParams (env : Environment) : Option (Array (Name × Bool)) :=
  match env.find? `Ctx.mk with
  | some (.ctorInfo cv) => Id.run do
    let total := cv.numParams + cv.numFields
    let mut ty := cv.type
    let mut out : Array (Name × Bool) := #[]
    for idx in [:total] do
      match ty.consumeMData with
      | .forallE nm _ body _ =>
        out := out.push (nm.eraseMacroScopes, decide (idx >= cv.numParams))
        ty := body
      | _ => return none
    return some out
  | _ => none

partial def resolveCtxMkBindSig (env : Environment) (ctorParams : Array (Name × Bool))
    (constMeta : Std.HashMap Name AliasBindMeta) (fvarMeta : Std.HashMap FVarId AliasBindMeta)
    (rhsSpanExprs : Std.HashMap (Nat × Nat) Expr) (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr)
    (lctx : LocalContext) (fuel : Nat) (e : Expr) : Option CtxMkBindSig :=
  if fuel == 0 then none
  else
    let recSig (ex : Expr) := resolveCtxMkBindSig env ctorParams constMeta fvarMeta rhsSpanExprs spanKindExprs lctx (fuel - 1) ex
    let (eCore, topMarkedUser, topB2First) := peelUserLamMData e
    match eCore with
    | .lam nm _ body _ =>
      if topMarkedUser then
        (recSig body).map fun sig => { sig with params := #[(nm.eraseMacroScopes, false)] ++ sig.params }
      else
        let tagFid : FVarId := ⟨Name.mkNum `_cae_eta fuel⟩
        (recSig (body.instantiate1 (.fvar tagFid))).map fun sig =>
          let isField := sig.etaFieldTags.contains tagFid && !sig.userConsumedTags.contains tagFid
          { sig with
            params := #[(nm.eraseMacroScopes, isField)] ++ sig.params
            etaFieldTags := sig.etaFieldTags.erase tagFid
            userConsumedTags := sig.userConsumedTags.erase tagFid }
    | .letE _ _ val body _ => recSig (body.instantiate1 val)
    | head =>
      let rawFn := head.getAppFn
      let (fn, fnMarkedUser, fnB2First) := peelUserLamMData rawFn
      let b2First := topB2First || fnB2First
      let args := head.getAppArgs
      match fn with
      | .lam _ _ body _ =>
        if args.isEmpty then none
        else
          let consumedByUser : Option FVarId :=
            if fnMarkedUser then
              match args[0]!.consumeMData with
              | .fvar fid => if isEtaTagFVar fid then some fid else none
              | _ => none
            else none
          let reduced := (args.extract 1 args.size).foldl mkApp (body.instantiate1 args[0]!)
          (recSig reduced).map fun sig =>
            match consumedByUser with
            | some fid => { sig with userConsumedTags := sig.userConsumedTags.insert fid }
            | none => sig
      | .letE _ _ val body _ => recSig (args.foldl mkApp (body.instantiate1 val))
      | .const cname _ =>
        if cname == `Ctx.mk then
          applyCtxMkSigExprArgs { params := ctorParams } args
        else if cname == ``id && args.size >= 2 then
          recSig ((args.extract 2 args.size).foldl mkApp args[1]!)
        else if cname == ``ite && args.size >= 5 then
          (recSig (if b2First then args[4]! else args[3]!)).bind (applyCtxMkSigExprArgs · (args.extract 5 args.size))
        else if cname == ``dite && args.size >= 5 then
          ((recSig (if b2First then args[4]! else args[3]!)).bind (applyCtxMkSigArgs · 1)).bind (applyCtxMkSigExprArgs · (args.extract 5 args.size))
        else if cname == ``cond && args.size >= 4 then
          (recSig (if b2First then args[3]! else args[2]!)).bind (applyCtxMkSigExprArgs · (args.extract 4 args.size))
        else match constMeta.get? cname, env.find? cname with
          | some mt, some (.defnInfo dv) =>
            if mt.blockedAll then none
            else
              let hlams := mt.headerLamCount?.getD 0
              let rplan := mt.rhsPlan?.getD (.leaf 0)
              (recSig (applyHeaderAndRhsPlan hlams rplan dv.value)).bind fun sig =>
                applyCtxMkSigExprArgs (applyAliasMetaToSig sig mt (mt.headerLamCount?.isSome && mt.rhsPlan?.isSome)) args
          | none, some (.defnInfo dv) =>
            recSig (if args.isEmpty then dv.value else dv.value.beta args)
          | none, some (.recInfo rv) =>
            let rules := rv.rules.toArray
            let minorStart := rv.numParams + rv.numMotives
            let majorIdx := rv.getMajorIdx
            if rv.numMinors == 0 || rules.size != rv.numMinors || args.size <= majorIdx then none
            else Id.run do
              let mut common? : Option CtxMkBindSig := none
              for i in [:rv.numMinors] do
                let nMinorArgs := (stripLeadingLams rules[i]!.rhs).getAppNumArgs
                let br? := (recSig args[minorStart + i]!).bind (applyCtxMkSigArgs · nMinorArgs)
                match br?, common? with
                | none, _ => return none
                | some br, none => common? := some br
                | some br, some cm =>
                  if !sameCtxMkBindSig cm br then return none
              return common?.bind (applyCtxMkSigExprArgs · (args.extract (majorIdx + 1) args.size))
          | _, _ => none
      | .fvar fid =>
        if isEtaTagFVar fid then none
        else
          let mt? := fvarMeta.get? fid
          if mt?.any (·.blockedAll) then none
          else
            let val? := match lctx.find? fid with
              | some ld => match ld.value? with
                | some v => some v
                | none => mt?.bind (·.rhsSpan?) |>.bind rhsSpanExprs.get?
              | none => mt?.bind (·.rhsSpan?) |>.bind rhsSpanExprs.get?
            match val? with
            | some rhs =>
              let hlam? := match mt? with
                | some mt =>
                  match mt.rhsKey?.bind spanKindExprs.get? with
                  | some re => some (countLeadingLams rhs - countLeadingLams re)
                  | none => mt.headerLamCount?
                | none => some 0
              let rplan := match mt?.bind (·.rhsPlan?) with
                | some p => p
                | none => .leaf 0
              (recSig (applyHeaderAndRhsPlan (hlam?.getD 0) rplan rhs)).bind fun sig =>
                let sig' := match mt? with
                  | some mt => applyAliasMetaToSig sig mt (hlam?.isSome && mt.rhsPlan?.isSome)
                  | none => sig
                applyCtxMkSigExprArgs sig' args
            | none => none
      | _ => none

def resolveCtxMkParams (env : Environment) (constMeta : Std.HashMap Name AliasBindMeta)
    (fvarMeta : Std.HashMap FVarId AliasBindMeta) (rhsSpanExprs : Std.HashMap (Nat × Nat) Expr)
    (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr) (lctx : LocalContext)
    (fuel : Nat) (plan : SpinePlan) (e : Expr) : Option (Array (Name × Bool)) :=
  match getCtxMkParams env with
  | some ctorParams =>
    (resolveCtxMkBindSig env ctorParams constMeta fvarMeta rhsSpanExprs spanKindExprs lctx fuel (applySpinePlan plan e)).map (·.params)
  | none => none

def resolveCtxMkOverridden (env : Environment) (constMeta : Std.HashMap Name AliasBindMeta)
    (fvarMeta : Std.HashMap FVarId AliasBindMeta) (rhsSpanExprs : Std.HashMap (Nat × Nat) Expr)
    (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr) (lctx : LocalContext)
    (fuel : Nat) (e : Expr) : Option (Std.HashSet Name) :=
  match getCtxMkParams env with
  | some ctorParams =>
    (resolveCtxMkBindSig env ctorParams constMeta fvarMeta rhsSpanExprs spanKindExprs lctx fuel e).map (·.overridden)
  | none => none

partial def unwrapParenAscrSyntax (stx : Syntax) : Syntax :=
  if (stx.getKind == `Lean.Parser.Term.paren && stx.getNumArgs == 3)
     || (stx.getKind == `Lean.Parser.Term.typeAscription && stx.getNumArgs > 1) then
    unwrapParenAscrSyntax stx[1]
  else stx

partial def hasFixedCtxCodomain (ty : Expr) : Bool :=
  match ty.consumeMData with
  | .forallE _ _ body _ => hasFixedCtxCodomain body
  | rest => rest.getAppFn.consumeMData.isConstOf `Ctx

def hasFixedCtxFnHead (env : Environment) (lctx : LocalContext) (e : Expr) : Bool :=
  match (stripLeadingLams e).consumeMData.getAppFn.consumeMData with
  | .const cname _ =>
    if cname == `Ctx.mk then true
    else match env.find? cname with
      | some ci => hasFixedCtxCodomain ci.type
      | none => false
  | .fvar fid =>
    match lctx.find? fid with
    | some ld => hasFixedCtxCodomain ld.type
    | none => false
  | _ => false

def collectPrefixForallNames (ty : Expr) (n : Nat) : Std.HashSet Name := Id.run do
  let mut cur := ty
  let mut out : Std.HashSet Name := {}
  for _ in [:n] do
    match cur.consumeMData with
    | .forallE nm _ body _ =>
      out := out.insert nm.eraseMacroScopes
      cur := body
    | _ => break
  return out

partial def incompleteWrapperOwnParamNames (env : Environment) (e : Expr) : Std.HashSet Name :=
  let head := e.consumeMData
  let fn := head.getAppFn.consumeMData
  let args := head.getAppArgs
  let nArgs := args.size
  match fn with
  | .const cname _ =>
    if cname == ``id && nArgs >= 2 then
      incompleteWrapperOwnParamNames env ((args.extract 2 nArgs).foldl mkApp args[1]!)
    else
      let req? : Option Nat :=
        if cname == ``id && nArgs < 2 then some 2
        else if cname == ``cond && nArgs < 4 then some 4
        else if (cname == ``ite || cname == ``dite) && nArgs < 5 then some 5
        else match env.find? cname with
          | some (.recInfo rv) => if nArgs <= rv.getMajorIdx then some (rv.getMajorIdx + 1) else none
          | _ => none
      match req?, env.find? cname with
      | some req, some ci => collectPrefixForallNames ci.type req
      | _, _ => {}
  | _ => {}

partial def sliceWrapperFnFromFullApp? (env : Environment) (fullAppExpr : Expr) : Option Expr :=
  let head := stripLeadingLams fullAppExpr
  let fn := head.getAppFn
  let args := head.getAppArgs
  match fn.consumeMData with
  | .const cname _ =>
    if cname == ``id && args.size >= 2 && !(incompleteWrapperOwnParamNames env args[1]!).isEmpty then
      sliceWrapperFnFromFullApp? env ((args.extract 2 args.size).foldl mkApp args[1]!)
    else
      let keep? : Option Nat :=
        if cname == ``id && args.size > 2 then some 2
        else if cname == ``cond && args.size > 4 then some 4
        else if (cname == ``ite || cname == ``dite) && args.size > 5 then some 5
        else match env.find? cname with
          | some (.recInfo rv) =>
            let req := rv.getMajorIdx + 1
            if args.size > req then some req else none
          | _ => none
      keep?.map fun k => (args.extract 0 k).foldl mkApp fn
  | _ => none

def isPolyWrapperHeadSyntax (fnStx : Syntax) : Bool :=
  match unwrapFnHeadIdent? fnStx with
  | some (hdNm, _) => isIdHeadName hdNm || isCondHeadName hdNm || isIteHeadName hdNm
  | none => false

def lookupAppFnExpr? (env : Environment) (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr)
    (appStx : Syntax) (fullAppExpr : Expr) : Option Expr × Std.HashSet Name :=
  let fnStx := appStx[0]
  let raw? :=
    let direct? :=
      match fnStx.getPos? (canonicalOnly := false), fnStx.getTailPos? (canonicalOnly := false) with
      | some b, some e => spanKindExprs.get? (b.byteIdx, e.byteIdx, fnStx.getKind)
      | _, _ => none
    match direct? with
    | some e => some e
    | none =>
      let core := unwrapParenAscrSyntax fnStx
      match core.getPos? (canonicalOnly := false), core.getTailPos? (canonicalOnly := false) with
      | some b, some e =>
        match spanKindExprs.get? (b.byteIdx, e.byteIdx, core.getKind) with
        | some ex => some ex
        | none => spanKindExprs.get? (b.byteIdx, e.byteIdx, `Lean.Parser.Term.app)
      | _, _ => none
  match raw? with
  | some fnExpr =>
    let ownParams := incompleteWrapperOwnParamNames env fnExpr
    if !ownParams.isEmpty then
      match sliceWrapperFnFromFullApp? env fullAppExpr with
      | some sliced => (some sliced, ownParams)
      | none => (some fnExpr, ownParams)
    else (some fnExpr, {})
  | none =>
    let fallbackOwn := match (stripLeadingLams fullAppExpr).consumeMData.getAppFn.consumeMData with
      | c@(.const _ _) => incompleteWrapperOwnParamNames env c
      | _ => {}
    (sliceWrapperFnFromFullApp? env fullAppExpr, fallbackOwn)

def hasSourceSpan (stx : Syntax) : Bool :=
  (stx.getPos? (canonicalOnly := false)).isSome && (stx.getTailPos? (canonicalOnly := false)).isSome

partial def findIdentWithId (stx : Syntax) (target : Name) : Option Syntax :=
  match stx with
  | .ident _ _ id _ => if (id == target || id.toString == target.toString) && hasSourceSpan stx then some stx else none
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

def buildAutoCtxConsts (env : Environment) (userDecls : Std.HashSet Name := {}) : Std.HashSet Name := Id.run do
  let base : Array Name :=
    #[ `Ctx, `Ctx.mk, `Ctx.rec, `Ctx.recOn, `Ctx.casesOn, `Ctx.ndrec, `Ctx.ndrecOn
     , `Ctx.below, `Ctx.ibelow, `Ctx.brecOn, `Ctx.binductionOn, `Ctx.ctorIdx
     , `Ctx.noConfusion, `Ctx.noConfusionType, `Ctx.sizeOf_spec, `Ctx.eq_1 ]
  let mut s : Std.HashSet Name := {}
  for nm in base do
    if !userDecls.contains nm then
      s := s.insert nm
  if let some sinfo := getStructureInfo? env `Ctx then
    s := s.insert `Ctx
    for fi in sinfo.fieldInfo do
      if !userDecls.contains fi.projFn then
        s := s.insert fi.projFn
  return s

partial def collectSyntaxIdentShorts (stx : Syntax) (acc : Std.HashSet String) : Std.HashSet String :=
  match stx with
  | .ident _ rawVal id _ => Id.run do
    let r := rawVal.toString
    let mut s := acc.insert r |>.insert id.toString
    for piece in r.splitOn "." do
      if !piece.isEmpty then s := s.insert piece
    for comp in id.components do
      let cs := comp.toString
      if !cs.isEmpty then s := s.insert cs
    return s
  | .node _ _ args => args.foldl (fun a c => collectSyntaxIdentShorts c a) acc
  | _ => acc

def collectUsedIdentShorts (cmds : Array Syntax) (trees : PersistentArray InfoTree) (seed : Std.HashSet String) : IO (Std.HashSet String) := do
  let mut s := cmds.foldl (fun a c => collectSyntaxIdentShorts c a) seed
  let ref ← IO.mkRef s
  for tree in trees do
    tree.visitM' (postNode := fun _ info _ => do
      match info with
      | .ofFieldInfo fi =>
        ref.modify (fun m => m.insert fi.fieldName.toString)
      | .ofTermInfo ti =>
        if let .fvar fid := ti.expr.consumeMData then
          if let some ldecl := ti.lctx.find? fid then
            ref.modify fun m =>
              ldecl.userName.components.foldl (fun a c => a.insert c.toString) (m.insert ldecl.userName.toString)
      | _ => pure ())
  s ← ref.get
  return s

def collectFileEdits (env : Environment) (src : String) (cmds : Array Syntax) (trees : PersistentArray InfoTree)
    (constAliasMeta : Std.HashMap Name AliasBindMeta)
    (spanKindExprs : Std.HashMap (Nat × Nat × SyntaxNodeKind) Expr)
    (constShortMap fieldShortMap : Std.HashMap Name String) : IO String := do
  let mut edits : Std.HashMap Nat (Nat × String) := {}
  let mut ctxFieldBinderSpans : Std.HashMap (Nat × Nat) (Name × String) := {}
  let addSpan (stx : Syntax) (repl : String) (m : Std.HashMap Nat (Nat × String)) :=
    match stx.getPos? (canonicalOnly := true), stx.getTailPos? (canonicalOnly := true) with
    | some b, some e => m.insert b.byteIdx (e.byteIdx, repl)
    | _, _ => m
  let recordFieldBinder (stx : Syntax) (origName : Name) (newShort : String)
      (m : Std.HashMap (Nat × Nat) (Name × String)) :=
    match stx.getPos? (canonicalOnly := false), stx.getTailPos? (canonicalOnly := false) with
    | some b, some e => m.insert (b.byteIdx, e.byteIdx) (origName, newShort)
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
      let curNs := nsStack.foldl (fun acc n => if n.isAnonymous then acc else acc ++ n) Name.anonymous
      if ik == `Lean.Parser.Command.structure && resolveScopedDeclName curNs (getDeclShortName inner) == `Ctx then
        for fb in inner[4][2][0].getArgs do
          if fb.getKind == `Lean.Parser.Command.structSimpleBinder then
            let fid := fb[1].getId
            if let some newF := fieldShortMap.get? fid then
              edits := addSpan fb[1] newF edits
              ctxFieldBinderSpans := recordFieldBinder fb[1] fid newF ctxFieldBinderSpans
          else if fb.getKind == `Lean.Parser.Command.structExplicitBinder
               || fb.getKind == `Lean.Parser.Command.structImplicitBinder
               || fb.getKind == `Lean.Parser.Command.structInstBinder then
            for fId in fb[2].getArgs do
              let fid := fId.getId
              if let some newF := fieldShortMap.get? fid then
                edits := addSpan fId newF edits
                ctxFieldBinderSpans := recordFieldBinder fId fid newF ctxFieldBinderSpans
      else if ik == `Lean.Parser.Command.definition || ik == `Lean.Parser.Command.theorem then
        let declIdNode := inner[1]
        let idStx := if declIdNode.getKind == `Lean.Parser.Command.declId then declIdNode[0] else declIdNode
        let fullNm := resolveScopedDeclName curNs idStx.getId
        if let some newShort := constShortMap.get? fullNm then
          edits := addSpan idStx (replaceLastIdentSegment idStx.getId newShort) edits
  let (letSpanMeta, letRhsSpans) := cmds.foldl (fun a c => collectLetIdAliasSpans c a) ({}, {})
  let ctxFieldFVarsRef ← IO.mkRef ({} : Std.HashMap FVarId (Name × String))
  let fvarAliasMetaRef ← IO.mkRef ({} : Std.HashMap FVarId AliasBindMeta)
  let rhsSpanExprsRef ← IO.mkRef ({} : Std.HashMap (Nat × Nat) Expr)
  if !ctxFieldBinderSpans.isEmpty || !letSpanMeta.isEmpty || !letRhsSpans.isEmpty then
    for tree in trees do
      tree.visitM' (postNode := fun _ info _ => do
        if let .ofTermInfo ti := info then
          if let (some b, some e) := (ti.stx.getPos? (canonicalOnly := false), ti.stx.getTailPos? (canonicalOnly := false)) then
            let sp := (b.byteIdx, e.byteIdx)
            if ti.isBinder then
              if let .fvar fid := ti.expr.consumeMData then
                if let some pair := ctxFieldBinderSpans.get? sp then
                  ctxFieldFVarsRef.modify (fun m => m.insert fid pair)
                if let some mt := letSpanMeta.get? sp then
                  fvarAliasMetaRef.modify (fun m => m.insert fid mt)
            else if letRhsSpans.contains sp then
              rhsSpanExprsRef.modify (fun m => m.insert sp ti.expr))
  let ctxFieldFVars ← ctxFieldFVarsRef.get
  let fvarAliasMeta ← fvarAliasMetaRef.get
  let rhsSpanExprs ← rhsSpanExprsRef.get
  let shorthandSpans := cmds.foldl (fun a c => collectShorthandFieldSpans c a) {}
  let termEditsRef ← IO.mkRef edits
  let shorthandFieldEditsRef ← IO.mkRef ({} : Std.HashMap Nat (Nat × String × String))
  for tree in trees do
    tree.visitM' (postNode := fun _ info _ => do
      match info with
      | .ofFieldInfo fi =>
        if let some newShort := constShortMap.get? fi.projName then
          let rawFname := fi.fieldName.toString (escape := false)
          let quotedFname := "«" ++ rawFname ++ "»"
          let projFieldStx? :=
            if fi.stx.getKind == `Lean.Parser.Term.proj && fi.stx[2].isIdent && fi.stx[2].getId == fi.fieldName && hasSourceSpan fi.stx[2] then
              some fi.stx[2]
            else
              findIdentWithId fi.stx fi.fieldName
          let stx := projFieldStx?.getD fi.stx
          if let (some b, some e) := (stx.getPos? (canonicalOnly := false), stx.getTailPos? (canonicalOnly := false)) then
            let slice := String.Pos.Raw.extract src b e
            if slice == rawFname || slice == quotedFname then
              if shorthandSpans.contains (b.byteIdx, e.byteIdx) then
                shorthandFieldEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, newShort, slice))
              else
                termEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, newShort))
            else if slice.endsWith ("." ++ rawFname) then
              let fStart := e.byteIdx - rawFname.utf8ByteSize
              termEditsRef.modify (fun m => m.insert fStart (e.byteIdx, newShort))
            else if slice.endsWith ("." ++ quotedFname) then
              let fStart := e.byteIdx - quotedFname.utf8ByteSize
              termEditsRef.modify (fun m => m.insert fStart (e.byteIdx, newShort))
      | .ofTermInfo ti =>
        if !ti.isBinder then
          if ti.stx.getKind == `Lean.Parser.Term.app then
            let (fn0Expr?, wrapperOwnParams) := lookupAppFnExpr? env spanKindExprs ti.stx ti.expr
            let fixedCtxHead := hasFixedCtxFnHead env ti.lctx ti.expr
            let fnPlan? :=
              if isPolyWrapperHeadSyntax ti.stx[0] then analyzeAppFnSpine ti.stx fixedCtxHead fn0Expr?.isSome
              else match analyzeAppFnSpine ti.stx[0] fixedCtxHead fn0Expr?.isSome with
                | some p@(.branch2 _ _ rem _ _ _) =>
                  if rem.isEmpty then some p else analyzeAppFnSpine ti.stx fixedCtxHead fn0Expr?.isSome
                | other => other
            if let some fnPlan := fnPlan? then
              let shouldRenameLhs? : Option (Name → Bool) :=
                match fn0Expr? with
                | some fn0Expr =>
                  (resolveCtxMkParams env constAliasMeta fvarAliasMeta rhsSpanExprs spanKindExprs ti.lctx 256 fnPlan fn0Expr).map
                    fun params lhsId =>
                      !wrapperOwnParams.contains lhsId && (params.find? (·.1 == lhsId)).map (·.2) == some true
                | none =>
                  (resolveCtxMkOverridden env constAliasMeta fvarAliasMeta rhsSpanExprs spanKindExprs ti.lctx 256 ti.expr).map
                    fun overridden lhsId => !wrapperOwnParams.contains lhsId && !overridden.contains lhsId
              if let some shouldRenameLhs := shouldRenameLhs? then
                for arg in ti.stx[1].getArgs do
                  if arg.getKind == `Lean.Parser.Term.namedArgument then
                    let lhs := arg[1]
                    if lhs.isIdent && shouldRenameLhs lhs.getId then
                      if let some newF := fieldShortMap.get? lhs.getId then
                        if let (some b, some e) := (lhs.getPos? (canonicalOnly := false), lhs.getTailPos? (canonicalOnly := false)) then
                          let rawLhs := String.Pos.Raw.extract src b e
                          if stripGuillemets rawLhs == lhs.getId.toString (escape := false) then
                            termEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, newF))
          match ti.expr.consumeMData with
          | .const cname _ =>
            if let some newShort := constShortMap.get? cname then
              let targetStx :=
                if ti.stx.getKind == `Lean.Parser.Term.dotIdent && hasSourceSpan ti.stx[1] then ti.stx[1] else ti.stx
              if let (some b, some e) := (targetStx.getPos? (canonicalOnly := false), targetStx.getTailPos? (canonicalOnly := false)) then
                let rawTxt := String.Pos.Raw.extract src b e
                if let some parsedId := parsePureIdentPath rawTxt then
                  if (!targetStx.isIdent || targetStx.getId == parsedId) && lastNameComponent parsedId == lastNameComponent cname && (lastNameComponent cname).isSome then
                    termEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, replaceLastIdentSegment parsedId newShort))
          | .fvar fid =>
            if let some (origF, newF) := ctxFieldFVars.get? fid then
              if let (some b, some e) := (ti.stx.getPos? (canonicalOnly := false), ti.stx.getTailPos? (canonicalOnly := false)) then
                let rawTxt := String.Pos.Raw.extract src b e
                if ti.stx.isIdent && ti.stx.getId == origF && parseEscapedName rawTxt == origF then
                  termEditsRef.modify (fun m => m.insert b.byteIdx (e.byteIdx, newF))
          | _ => pure ()
      | _ => pure ())
  let mut finalEdits ← termEditsRef.get
  for (sByte, (eByte, newShort, origSlice)) in (← shorthandFieldEditsRef.get).toList do
    let rhs := match finalEdits.get? sByte with
      | some (e2, termRepl) => if e2 == eByte then termRepl else origSlice
      | none => origSlice
    finalEdits := finalEdits.insert sByte (eByte, s!"{newShort} := {rhs}")
  return applyByteEdits src finalEdits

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
        let declShort := getDeclShortName inner
        let curNs := nsStack.foldl (fun acc n => if n.isAnonymous then acc else acc ++ n) Name.anonymous
        out := out.push (resolveScopedDeclName curNs declShort)
  return out

def runAnonymize (axPath clPath outAxPath outClPath targetName : String) : IO Json := do
  let hasClaim := clPath != "-" && outClPath != "-"
  let initParseEnv ← importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
  let axSrc ← readLeanSource axPath
  let (axEnv, axCmds, axTrees) ← elaborateOnBaseEnv initParseEnv axSrc "ProjectAxioms.lean"
  let mut clData? : Option (Environment × String × Array Syntax × PersistentArray InfoTree) := none
  if hasClaim then
    let clSrc ← readLeanSource clPath
    let (clEnv, clCmds, clTrees) ← elaborateOnBaseEnv axEnv clSrc "Claim.lean"
    clData? := some (clEnv, clSrc, clCmds, clTrees)
  let mut usedShorts : Std.HashSet String := {targetName, "Ctx", "Gamma", "Γ", "Claim"}
  for rs in reservedSlotShorts do
    usedShorts := usedShorts.insert rs
  usedShorts ← collectUsedIdentShorts axCmds axTrees usedShorts
  if let some (_, _, clCmds, clTrees) := clData? then
    usedShorts ← collectUsedIdentShorts clCmds clTrees usedShorts
  let axUserDecls := collectUserDeclNames axCmds
  let clUserDecls := match clData? with | some (_, _, clCmds, _) => collectUserDeclNames clCmds | none => #[]
  let axSpanKindExprs ← collectSpanKindExprs axTrees
  let clSpanKindExprs ← match clData? with
    | some (_, _, _, clTrees) => collectSpanKindExprs clTrees
    | none => pure {}
  let mut constAliasMeta := collectConstAliasMeta axCmds {} (some axEnv) axSpanKindExprs
  if let some (clEnv, _, clCmds, _) := clData? then
    constAliasMeta := collectConstAliasMeta clCmds constAliasMeta (some clEnv) clSpanKindExprs
  let mut userDeclSet : Std.HashSet Name := {}
  for cn in axUserDecls do userDeclSet := userDeclSet.insert cn
  for cn in clUserDecls do userDeclSet := userDeclSet.insert cn
  let autoCtxConsts := buildAutoCtxConsts axEnv userDeclSet
  let mut nextIdx : Nat := 0
  let mut renamedCount : Nat := 0
  let mut constFullMap : Std.HashMap Name Name := {}
  let mut constShortMap : Std.HashMap Name String := {}
  let mut fieldShortMap : Std.HashMap Name String := {}
  let mut expectedTargets : Array Name := #[]
  if let some sinfo := getStructureInfo? axEnv `Ctx then
    for fname in sinfo.fieldNames do
      if let some fi := getFieldInfo? axEnv `Ctx fname then
        nextIdx := nextIdx + 1
        while usedShorts.contains (formatZName nextIdx) do
          nextIdx := nextIdx + 1
        let z := formatZName nextIdx
        usedShorts := usedShorts.insert z
        renamedCount := renamedCount + 1
        fieldShortMap := fieldShortMap.insert fi.fieldName z
        constShortMap := constShortMap.insert fi.projFn z
        constFullMap := constFullMap.insert fi.projFn (Name.mkStr `Ctx z)
        expectedTargets := expectedTargets.push fi.projFn
  let tgtNm := Name.mkSimple targetName
  for cn in axUserDecls do
    if !autoCtxConsts.contains cn then
      expectedTargets := expectedTargets.push cn
      if cn != `Ctx && cn != `Gamma && cn != `Γ && cn != tgtNm then
        nextIdx := nextIdx + 1
        while usedShorts.contains (formatZName nextIdx) do
          nextIdx := nextIdx + 1
        let z := formatZName nextIdx
        usedShorts := usedShorts.insert z
        renamedCount := renamedCount + 1
        constShortMap := constShortMap.insert cn z; constFullMap := constFullMap.insert cn (cn.getPrefix.str z)
  let mut anonClWritten := false
  let mut clOutText := ""
  if let some (clEnv, clSrc, clCmds, clTrees) := clData? then
    for cn in clUserDecls do
      expectedTargets := expectedTargets.push cn
      let isProt := match cn with | .str `Claim s => isReservedClaimShort s | _ => false
      if !isProt then
        nextIdx := nextIdx + 1
        while usedShorts.contains (formatZName nextIdx) do
          nextIdx := nextIdx + 1
        let z := formatZName nextIdx
        usedShorts := usedShorts.insert z
        renamedCount := renamedCount + 1
        constShortMap := constShortMap.insert cn z; constFullMap := constFullMap.insert cn (cn.getPrefix.str z)
    clOutText ← collectFileEdits clEnv clSrc clCmds clTrees constAliasMeta clSpanKindExprs constShortMap fieldShortMap
  let axOutText ← collectFileEdits axEnv axSrc axCmds axTrees constAliasMeta axSpanKindExprs constShortMap fieldShortMap
  IO.FS.writeFile outAxPath axOutText
  if clData?.isSome then
    IO.FS.writeFile outClPath clOutText
    anonClWritten := true
  return Json.mkObj [
    ("ok", .bool true), ("renamed_count", .num renamedCount), ("claim_anonymized", .bool anonClWritten),
    ("const_map", Json.mkObj (constFullMap.toList.map fun (k, v) => (k.toString, .str v.toString))),
    ("field_map", Json.mkObj (fieldShortMap.toList.map fun (k, v) => (k.toString, .str v))),
    ("expected_targets", .arr (expectedTargets.map fun n => .str n.toString)),
    ("user_decls", .arr ((axUserDecls ++ clUserDecls).map fun n => .str n.toString))
  ]

def isUserModConst (origEnv : Environment) (n : Name) : Bool :=
  match origEnv.getModuleIdxFor? n with
  | none => origEnv.contains n
  | some idx =>
    match origEnv.header.moduleNames[idx.toNat]? with
    | some mn => mn == `ProjectAxioms || mn == `Claim
    | none => false

partial def mapConstPrefix (cmap : Std.HashMap Name Name) (explicitTargets : Std.HashSet Name) (n : Name) : Name :=
  if let some v := cmap.get? n then v
  else if explicitTargets.contains n then n
  else match n with
    | .str pref last =>
      let pref' := mapConstPrefix cmap explicitTargets pref
      if pref' == pref then n else Name.mkStr pref' last
    | .num pref k =>
      let pref' := mapConstPrefix cmap explicitTargets pref
      if pref' == pref then n else Name.mkNum pref' k
    | _ => n

def mapConstName (origEnv : Environment) (cmap : Std.HashMap Name Name)
    (explicitTargets : Std.HashSet Name) (n : Name) : Name :=
  if let some v := cmap.get? n then v
  else if !explicitTargets.contains n && isUserModConst origEnv n then
    mapConstPrefix cmap explicitTargets n
  else n

def rewriteExprConsts (origEnv : Environment) (cmap : Std.HashMap Name Name)
    (explicitTargets : Std.HashSet Name) (e : Expr) : Expr :=
  e.replace fun sub => match sub with
    | .const cn lvls =>
      let cn' := mapConstName origEnv cmap explicitTargets cn
      if cn' == cn then none else some (.const cn' lvls)
    | _ => none

def collectSourceUserDeclsForModule (initParseEnv : Environment) (modName : Name) (fileName : String) : IO (Array Name) := do
  let oleanPath ← try
    findOLean modName
  catch e =>
    throw <| IO.userError s!"failed to locate olean for module {modName}: {e}"
  let srcPath := oleanPath.withExtension "lean"
  if !(← srcPath.pathExists) then
    throw <| IO.userError s!"missing source file for module {modName}: {srcPath}"
  let src ← try
    readLeanSource srcPath.toString
  catch e =>
    throw <| IO.userError s!"failed to read source file {srcPath}: {e}"
  let ictx := Parser.mkInputContext src fileName
  let (_, hstate, hmsgs) ← Parser.parseHeader ictx
  if hmsgs.hasErrors then
    let mut errs : List String := []
    for msg in hmsgs.toList do
      if msg.severity == .error then errs := errs ++ [← msg.data.toString]
    throw <| IO.userError s!"header parse error in {fileName}: {String.intercalate "; " errs}"
  let pmctx : Parser.ParserModuleContext := { env := initParseEnv, options := {} }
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
  if m.hasErrors || !reachedEoi || !ictx.atEnd s.pos then
    let mut errs : List String := []
    for msg in m.toList do
      if msg.severity == .error then errs := errs ++ [← msg.data.toString]
    let detail := if errs.isEmpty then "incomplete command parse" else String.intercalate "; " errs
    throw <| IO.userError s!"source parse error in {fileName}: {detail}"
  return collectUserDeclNames cmds

def runVerifyAnonymize (mapJsonPath hasClaimStr : String) : IO Json := do
  let .ok mapJson := Json.parse (← IO.FS.readFile mapJsonPath) | return Json.mkObj [("ok", .bool false), ("error", .str "bad json")]
  let .ok (.obj kvs) := mapJson.getObjVal? "const_map" | return Json.mkObj [("ok", .bool false), ("error", .str "no const_map")]
  let mut cmap : Std.HashMap Name Name := {}
  let mut explicitTargets : Std.HashSet Name := {}
  let mut userDeclSet : Std.HashSet Name := {}
  for (k, v) in kvs.toList do
    if let .ok vs := v.getStr? then
      let kn := parseEscapedName k
      cmap := cmap.insert kn (parseEscapedName vs)
      explicitTargets := explicitTargets.insert kn
  if let .ok (.arr expArr) := mapJson.getObjVal? "expected_targets" then
    for item in expArr do
      if let .ok ts := item.getStr? then
        explicitTargets := explicitTargets.insert (parseEscapedName ts)
  if let .ok (.arr usrArr) := mapJson.getObjVal? "user_decls" then
    for item in usrArr do
      if let .ok ts := item.getStr? then
        userDeclSet := userDeclSet.insert (parseEscapedName ts)
  let hasClaim := hasClaimStr == "1" || hasClaimStr == "true"
  let initParseEnv ← importModules #[{ module := `Init }] {} (trustLevel := 0) (loadExts := true)
  for cn in (← collectSourceUserDeclsForModule initParseEnv `ProjectAxioms "ProjectAxioms.lean") do
    userDeclSet := userDeclSet.insert cn
  if hasClaim then
    for cn in (← collectSourceUserDeclsForModule initParseEnv `Claim "Claim.lean") do
      userDeclSet := userDeclSet.insert cn
  let origEnv ← importModules (if hasClaim then #[{ module := `Init }, { module := `ProjectAxioms }, { module := `Claim }] else #[{ module := `Init }, { module := `ProjectAxioms }]) {} (trustLevel := 0) (loadExts := false)
  let anonEnv ← importModules (if hasClaim then #[{ module := `Init }, { module := `AnonProjectAxioms }, { module := `AnonClaim }] else #[{ module := `Init }, { module := `AnonProjectAxioms }]) {} (trustLevel := 0) (loadExts := false)
  let autoCtxConsts := buildAutoCtxConsts origEnv userDeclSet
  let mut checkedCount : Nat := 0
  for idx in [:origEnv.header.moduleNames.size] do
    let mn := origEnv.header.moduleNames[idx]!
    if mn == `ProjectAxioms || mn == `Claim then
      for ci in origEnv.header.moduleData[idx]!.constants do
        let inExplicit := explicitTargets.contains ci.name
        let isAutoSub := !inExplicit && (
          autoCtxConsts.contains ci.name ||
          (ci.name.getPrefix != Name.anonymous && ci.name.getPrefix != `Ctx && origEnv.contains ci.name.getPrefix)
        )
        if (inExplicit || !ci.name.isInternal) && !isAutoSub then
          let cn' := mapConstName origEnv cmap explicitTargets ci.name
          match ci with
          | .defnInfo dv =>
            let some (.defnInfo dv') := anonEnv.find? cn' | return Json.mkObj [("ok", .bool false), ("error", .str s!"missing {cn'}")]
            let mTy := rewriteExprConsts origEnv cmap explicitTargets dv.type
            let mVal := rewriteExprConsts origEnv cmap explicitTargets dv.value
            let eqOk ← runMetaM anonEnv do return ((mTy.eqv dv'.type || (← isDefEq mTy dv'.type)) && (mVal.eqv dv'.value || (← isDefEq mVal dv'.value)))
            if !eqOk then return Json.mkObj [("ok", .bool false), ("error", .str s!"mismatch def {ci.name}")]
            checkedCount := checkedCount + 1
          | .thmInfo tv =>
            let some (.thmInfo tv') := anonEnv.find? cn' | return Json.mkObj [("ok", .bool false), ("error", .str s!"missing {cn'}")]
            let mTy := rewriteExprConsts origEnv cmap explicitTargets tv.type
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
