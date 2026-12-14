* presea_poll.prg - Presea side of the Chipa bridge (server/presea_bridge.py).
*
* DO presea_poll starts a background timer and returns, so Presea stays usable.
* Running it again stops it.
*
* Read-only by construction:
*   - only tables listed in presea_tablas.txt (next to this program) can be read
*   - they are opened NOUPDATE
*   - table and field names must exist; operators come from a fixed list
*   - request values are bound as memvars (m.vpN), never pasted into the SQL
LOCAL lcSelf

IF TYPE("_SCREEN.oChipa") = "O"
    _SCREEN.RemoveObject("oChipa")
    WAIT WINDOW NOWAIT "Chipa <-> Presea detenido"
    RETURN
ENDIF

lcSelf = SYS(16)
_SCREEN.NewObject("oChipa", "ChipaPoller", lcSelf)
_SCREEN.oChipa.cBase  = "https://CAMBIAR/presea"
_SCREEN.oChipa.cToken = "CAMBIAR"
_SCREEN.oChipa.cDir   = JUSTPATH(lcSelf)
_SCREEN.oChipa.Enabled = .T.
WAIT WINDOW NOWAIT "Chipa <-> Presea escuchando (DO presea_poll otra vez para parar)"


DEFINE CLASS ChipaPoller AS Timer
    Interval = 1000
    Enabled = .F.
    cBase = ""
    cToken = ""
    cDir = ""
    oHttp = .NULL.

    PROCEDURE Timer
        LOCAL lcJob
        THIS.Enabled = .F.
        TRY
            IF ISNULL(THIS.oHttp)
                * async GET: the bridge holds it open until there is a job
                THIS.oHttp = CREATEOBJECT("MSXML2.ServerXMLHTTP.6.0")
                THIS.oHttp.setTimeouts(5000, 5000, 15000, 15000)
                THIS.oHttp.open("GET", THIS.cBase + "/jobs", .T.)
                THIS.oHttp.setRequestHeader("X-Presea-Token", THIS.cToken)
                THIS.oHttp.send()
            ELSE
                IF THIS.oHttp.readyState = 4
                    lcJob = IIF(THIS.oHttp.status = 200, THIS.oHttp.responseText, "")
                    THIS.oHttp = .NULL.
                    IF !EMPTY(lcJob)
                        THIS.Handle(lcJob)
                    ENDIF
                ENDIF
            ENDIF
        CATCH
            THIS.oHttp = .NULL.
        ENDTRY
        THIS.Enabled = .T.
    ENDPROC

    PROCEDURE Handle(tcJob)
        LOCAL lcOut, llOk, loErr, lnSel
        LOCAL ARRAY laJob[1]
        IF ALINES(laJob, tcJob, 0, "|") < 3
            RETURN
        ENDIF
        lnSel = SELECT()
        llOk = .T.
        TRY
            lcOut = THIS.RunOp(@laJob)
        CATCH TO loErr
            llOk = .F.
            lcOut = TRANSFORM(loErr.ErrorNo) + ": " + loErr.Message
        ENDTRY
        USE IN SELECT("chipa_src")
        USE IN SELECT("curChipa")
        SELECT (lnSel)
        THIS.Post(laJob[1], llOk, lcOut)
    ENDPROC

    PROCEDURE RunOp(taJob)
        LOCAL lcXml, lnRows
        lcXml = ""
        lnRows = 0
        DO CASE
        CASE taJob[2] == "ping"
            RETURN ""
        CASE taJob[2] == "tablas"
            THIS.Tablas()
        CASE taJob[2] == "consultar" AND ALEN(taJob) >= 6
            lnRows = THIS.Consultar(taJob[3], taJob[4], VAL(taJob[5]), taJob[6])
        OTHERWISE
            ERROR "op no permitida: " + taJob[2]
        ENDCASE
        CURSORTOXML("curChipa", "lcXml", 1, 0, lnRows)
        RETURN lcXml
    ENDPROC

    PROCEDURE Permitidas(taT)
        LOCAL lcFile
        lcFile = ADDBS(THIS.cDir) + "presea_tablas.txt"
        IF !FILE(lcFile)
            ERROR "falta " + lcFile
        ENDIF
        RETURN ALINES(taT, UPPER(FILETOSTR(lcFile)), 1 + 4)
    ENDPROC

    PROCEDURE Tablas
        LOCAL lnT, lnF, i, j
        LOCAL ARRAY laT[1], laF[1]
        lnT = THIS.Permitidas(@laT)
        CREATE CURSOR curChipa (tabla C(30), campo C(128), tipo C(1), largo N(5), decimales N(3))
        FOR i = 1 TO lnT
            USE (laT[i]) AGAIN IN 0 ALIAS chipa_src NOUPDATE SHARED
            lnF = AFIELDS(laF, "chipa_src")
            FOR j = 1 TO lnF
                INSERT INTO curChipa VALUES (laT[i], laF[j, 1], laF[j, 2], laF[j, 3], laF[j, 4])
            ENDFOR
            USE IN chipa_src
        ENDFOR
    ENDPROC

    PROCEDURE Consultar(tcTabla, tcCampos, tnLimite, tcFiltros)
        LOCAL lnT, lnF, lnC, lnFil, i, lcSel, lcWhere, lcSql, lcCampo, lcOp, lcTipo, lcVal, lcVar, lcCond, llOk
        LOCAL ARRAY laT[1], laF[1], laC[1], laFil[1], laP[1]
        PRIVATE vp1, vp2, vp3, vp4, vp5

        tcTabla = UPPER(ALLTRIM(tcTabla))
        lnT = THIS.Permitidas(@laT)
        llOk = .F.
        FOR i = 1 TO lnT
            llOk = llOk OR laT[i] == tcTabla
        ENDFOR
        IF !llOk OR !THIS.EsNombre(tcTabla)
            ERROR "tabla no permitida: " + tcTabla
        ENDIF

        USE (tcTabla) AGAIN IN 0 ALIAS chipa_src NOUPDATE SHARED
        lnF = AFIELDS(laF, "chipa_src")

        lcSel = "*"
        IF !(tcCampos == "*")
            lcSel = ""
            lnC = ALINES(laC, UPPER(tcCampos), 1 + 4, ",")
            FOR i = 1 TO lnC
                IF EMPTY(THIS.TipoDe(@laF, lnF, laC[i]))
                    ERROR "campo inexistente: " + laC[i]
                ENDIF
                lcSel = lcSel + IIF(EMPTY(lcSel), "", ", ") + laC[i]
            ENDFOR
        ENDIF

        lcWhere = ""
        IF !(tcFiltros == "-")
            lnFil = ALINES(laFil, tcFiltros, 1 + 4, "^")
            IF lnFil > 5
                ERROR "maximo 5 filtros"
            ENDIF
            FOR i = 1 TO lnFil
                IF ALINES(laP, laFil[i], 0, "~") <> 3
                    ERROR "filtro mal formado"
                ENDIF
                lcCampo = UPPER(laP[1])
                lcOp = laP[2]
                lcTipo = THIS.TipoDe(@laF, lnF, lcCampo)
                IF EMPTY(lcTipo)
                    ERROR "campo inexistente: " + lcCampo
                ENDIF
                lcVal = STRCONV(laP[3], 14)
                lcVar = "vp" + TRANSFORM(i)
                DO CASE
                CASE INLIST(lcTipo, "N", "F", "I", "B", "Y")
                    STORE VAL(lcVal) TO (lcVar)
                CASE INLIST(lcTipo, "D", "T")
                    STORE DATE(VAL(LEFT(lcVal, 4)), VAL(SUBSTR(lcVal, 6, 2)), VAL(SUBSTR(lcVal, 9, 2))) TO (lcVar)
                    IF lcTipo = "T"
                        lcCampo = "TTOD(" + lcCampo + ")"
                    ENDIF
                CASE lcTipo = "L"
                    STORE (LOWER(lcVal) == "true") TO (lcVar)
                OTHERWISE
                    STORE lcVal TO (lcVar)
                ENDCASE
                llOk = INLIST(lcTipo, "C", "V", "M")
                DO CASE
                CASE lcOp == "=" AND llOk
                    lcCond = "ALLTRIM(" + lcCampo + ") == m." + lcVar
                CASE lcOp == "<>" AND llOk
                    lcCond = "!(ALLTRIM(" + lcCampo + ") == m." + lcVar + ")"
                CASE lcOp == "contiene" AND llOk
                    lcCond = "UPPER(m." + lcVar + ") $ UPPER(" + lcCampo + ")"
                CASE INLIST(lcOp, "=", "<>", ">", ">=", "<", "<=") AND !(lcOp == "contiene")
                    lcCond = lcCampo + " " + lcOp + " m." + lcVar
                OTHERWISE
                    ERROR "operador no permitido: " + lcOp
                ENDCASE
                lcWhere = lcWhere + IIF(EMPTY(lcWhere), "", " AND ") + lcCond
            ENDFOR
        ENDIF

        * only validated field names, fixed operators and memvar names reach the macro
        lcSql = "SELECT " + lcSel + " FROM chipa_src" + ;
            IIF(EMPTY(lcWhere), "", " WHERE " + lcWhere) + " INTO CURSOR curChipa NOFILTER"
        &lcSql
        RETURN IIF(BETWEEN(tnLimite, 1, 500), tnLimite, 100)
    ENDPROC

    PROCEDURE TipoDe(taF, tnF, tcCampo)
        LOCAL i
        IF THIS.EsNombre(tcCampo)
            FOR i = 1 TO tnF
                IF taF[i, 1] == tcCampo
                    RETURN taF[i, 2]
                ENDIF
            ENDFOR
        ENDIF
        RETURN ""
    ENDPROC

    PROCEDURE EsNombre(tcNombre)
        RETURN !EMPTY(tcNombre) AND LEN(tcNombre) <= 128 AND ISALPHA(tcNombre) AND ;
            EMPTY(CHRTRAN(UPPER(tcNombre), "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_", ""))
    ENDPROC

    PROCEDURE Post(tcId, tlOk, tcBody)
        LOCAL loHttp
        TRY
            loHttp = CREATEOBJECT("MSXML2.ServerXMLHTTP.6.0")
            loHttp.setTimeouts(5000, 5000, 15000, 15000)
            loHttp.open("POST", THIS.cBase + "/result?ok=" + IIF(tlOk, "1", "0") + "&id=" + tcId, .F.)
            loHttp.setRequestHeader("X-Presea-Token", THIS.cToken)
            loHttp.setRequestHeader("Content-Type", "text/plain; charset=utf-8")
            loHttp.send(tcBody)
        CATCH
        ENDTRY
    ENDPROC
ENDDEFINE
