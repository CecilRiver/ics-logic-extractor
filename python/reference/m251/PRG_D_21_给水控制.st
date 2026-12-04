(* ============================================================
   PLC .21  TM251MESE  给水控制
   POU: PRG_D        版本 v3（2026-12-03 按 Codex 审查修正）

   v3 相对 v2 的修正：
     1. 心跳防溢出：先判断再自增
     2. 模型定性为「分布式近似」；主汽流量是近似量，不参与控制计算，
        不作为 Python 六状态模型的等价实现
     3. trip 说明：只产生标志，不执行停机动作

   模型来源：physical_process.py 的给水侧
     参数：tau_feedwater=0.3  pump_to_feedwater_gain=0.8
           nominal feedwater_flow=1065.7  water_pump_speed=2500
   ============================================================ *)

PROGRAM PRG_D
VAR
    (* ===== 控制器 ===== *)
    Feedwater       : FB_FeedwaterSystem;
    HB_Timer        : TON;
    CommTimer       : TON;
    InitDone        : BOOL := FALSE;
    ResetController : BOOL;
    Ts              : REAL := 0.1;

    (* ===== 语义变量（名字与 Python 一致） ===== *)
    boiler_setpoint   : REAL := 157.6;
    water_setpoint    : REAL := 1065.7;
    feedwater_flow    : REAL := 1065.7;
    main_steam_flow   : REAL := 1064.0;
    water_pump_speed  : REAL := 2500.0;
    feedwater_target  : REAL;

    (* ===== 报警 / 危害 / 跳闸 ===== *)
    A_WATER_CUT       : BOOL;
    water_cut_margin  : REAL;
    H_FEEDWATER       : BOOL;
    alarm_any         : BOOL;
    hazard_any        : BOOL;
    trip_any          : BOOL;

    (* ===== 通信 ===== *)
    LastUpHB          : INT := -1;
    BspLast           : REAL := 157.6;
    Heartbeat         : INT;
    CommLost          : BOOL;
END_VAR

(* ------------------------------------------------------------
   0. 首次扫描复位
   ------------------------------------------------------------ *)
IF NOT InitDone THEN
    feedwater_flow   := 1065.7;
    main_steam_flow  := 1064.0;
    water_pump_speed := 2500.0;
    Heartbeat        := 0;
END_IF

(* ------------------------------------------------------------
   1. 与 .123 的心跳监视：5 秒收不到认为通信中断
   ------------------------------------------------------------ *)
IF NVL_M251_TO_MESE.Heartbeat <> LastUpHB THEN
    LastUpHB := NVL_M251_TO_MESE.Heartbeat;
    CommTimer(IN := FALSE);
ELSE
    CommTimer(IN := TRUE, PT := T#5S);
END_IF
CommLost := CommTimer.Q;

(* 锅炉指令：通信正常跟随 .123，中断则保持上次值 *)
IF CommLost THEN
    boiler_setpoint := BspLast;
ELSE
    boiler_setpoint := INT_TO_REAL(NVL_M251_TO_MESE.BoilerMasterCommand) / 10.0;
    BspLast := boiler_setpoint;
END_IF

ResetController := NOT InitDone;

(* ------------------------------------------------------------
   2. 给水控制器（PV = 给水流量，SP = 给水设定）
   ------------------------------------------------------------ *)
Feedwater(
    Reset          := ResetController,
    Ts             := Ts,
    BoilerSetpoint := boiler_setpoint,
    PressureBias   := GVL.HMI_PressureBias,
    MainSteamFlow  := main_steam_flow,
    FeedwaterFlow  := feedwater_flow
);
water_setpoint   := Feedwater.WaterSetpoint;
water_pump_speed := Feedwater.FeedwaterPumpSpeed;

(* ------------------------------------------------------------
   3. 给水侧物理过程
   ------------------------------------------------------------ *)
feedwater_target := 1065.7 + 0.8 * (water_pump_speed - 2500.0);
feedwater_flow := feedwater_flow + Ts * (feedwater_target - feedwater_flow) / 0.3;

(* 主汽流量：本机无煤量信息，按给水流量近似（仅用于显示与 FB 入参） *)
main_steam_flow := main_steam_flow + Ts * (feedwater_flow * 0.999 - main_steam_flow) / 3.8;

IF feedwater_flow < 0.0 THEN feedwater_flow := 0.0; END_IF
IF main_steam_flow < 0.0 THEN main_steam_flow := 0.0; END_IF

(* ------------------------------------------------------------
   4. 报警：A-WATER-CUT（|设定 − 实测| > 150 t/h）
   ------------------------------------------------------------ *)
A_WATER_CUT      := Feedwater.AlarmWaterDeviation;
water_cut_margin := Feedwater.AlarmMargin;

(* ------------------------------------------------------------
   5. 危害：给水流量 ≤ 184.8 t/h
   ------------------------------------------------------------ *)
H_FEEDWATER := feedwater_flow <= 184.8;

alarm_any  := A_WATER_CUT;
hazard_any := H_FEEDWATER;
trip_any   := hazard_any;

(* ------------------------------------------------------------
   6. 心跳（先判断再自增，避免溢出）
   ------------------------------------------------------------ *)
HB_Timer(IN := NOT HB_Timer.Q, PT := T#1S);
IF HB_Timer.Q THEN
    IF Heartbeat >= 32000 THEN
        Heartbeat := 0;
    ELSE
        Heartbeat := Heartbeat + 1;
    END_IF
END_IF

(* ------------------------------------------------------------
   7. 输出映射（唯一的 MB_Reg 段）
   ------------------------------------------------------------ *)
GVL.MB_Reg[0] := REAL_TO_INT(feedwater_flow * 10.0);
GVL.MB_Reg[1] := REAL_TO_INT(water_setpoint * 10.0);
GVL.MB_Reg[2] := 20;
GVL.MB_Reg[3] := BOOL_TO_INT(A_WATER_CUT);
GVL.MB_Reg[4] := Heartbeat;
GVL.MB_Reg[5] := REAL_TO_INT(main_steam_flow * 10.0);
GVL.MB_Reg[6] := BOOL_TO_INT(H_FEEDWATER);
GVL.MB_Reg[7] := REAL_TO_INT(water_cut_margin * 10.0);
GVL.MB_Reg[8] := BOOL_TO_INT(alarm_any);
GVL.MB_Reg[9] := BOOL_TO_INT(hazard_any);
GVL.MB_Reg[10] := BOOL_TO_INT(trip_any);
GVL.MB_Reg[11] := REAL_TO_INT(water_pump_speed / 10.0);

InitDone := TRUE;
