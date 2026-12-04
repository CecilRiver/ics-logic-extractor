(* ============================================================
   PLC .123  TM251MESC  主蒸汽 / 负荷控制
   POU: PRG_AB       版本 v5（2026-12-03 与现场运行版本一致）

   说明：本文件与 .123 上正在运行的版本逐行一致，作为交付源码。
   寄存器布局为 15 格（Modbus 可读窗口 [0..14]）：
     [0] 真实负荷      [1] 负荷指令     [2] 压力设定
     [3] 滑压压力      [4] 锅炉指令     [5] 心跳
     [6] 水冷壁温度    [7] 主汽压力     [8] A-BOILER-CUT
     [9] 报警余量      [10] 危害位打包  [11] alarm_any
     [12] hazard_any   [13] trip_any    [14] trip_type

   危害位打包（[10]）：
     bit0 = H-WATERWALL-001（水冷壁 > 475 ℃）
     bit1 = H-PRESSURE-001 （主汽压 > 28.3 MPa）

   Modbus 配置前提：Holding = 16，Input = 19
   （实测可读窗口长度 = min(Holding, Input) − 1 = 15）
   ============================================================ *)

PROGRAM PRG_AB
VAR
    LoadSteam       : FB_CombinedLoadSteamController;
    BoilerMaster    : FB_BoilerMasterController;
    HB_Timer        : TON;
    InitDone        : BOOL := FALSE;
    ResetController : BOOL;
    Ts              : REAL := 0.1;

    true_load             : REAL := 349.0;
    load_demand           : REAL := 349.0;
    load_output           : REAL := 349.0;
    steam_setpoint        : REAL := 23.7;
    main_steam_pressure   : REAL := 23.7;
    boiler_setpoint       : REAL := 157.6;
    coal_flow             : REAL := 157.4;
    main_steam_flow       : REAL := 1064.0;
    waterwall_temp        : REAL := 425.0;
    fuel_command          : REAL := 157.6;
    load_sliding_pressure : REAL := 23.7;

    A_BOILER_CUT      : BOOL;
    boiler_cut_margin : REAL;
    H_WATERWALL       : BOOL;
    H_PRESSURE        : BOOL;
    alarm_any         : BOOL;
    hazard_any        : BOOL;
    trip_any          : BOOL;
    trip_type         : INT;

    steam_target      : REAL;
    load_target       : REAL;

    run_time          : REAL := 0.0;
    load_swing        : REAL;

    Heartbeat         : INT;
END_VAR

(* ---------- 0. 首次扫描复位 ---------- *)
IF NOT InitDone THEN
    true_load           := 349.0;
    load_demand         := 349.0;
    load_output         := 349.0;
    steam_setpoint      := 23.7;
    main_steam_pressure := 23.7;
    boiler_setpoint     := 157.6;
    coal_flow           := 157.4;
    main_steam_flow     := 1064.0;
    waterwall_temp      := 425.0;
    fuel_command        := 157.6;
    run_time            := 0.0;
    Heartbeat           := 0;
END_IF

ResetController := NOT InitDone;

(* ---------- 1. 负荷调度激励：±15 t/h，240 s 周期 ---------- *)
run_time := run_time + Ts;
IF run_time >= 240.0 THEN
    run_time := 0.0;
END_IF
load_swing := 15.0 * SIN(2.0 * 3.14159265 * run_time / 240.0);
load_demand := true_load + load_swing;

(* ---------- 2. 负荷 / 主汽压控制器 ---------- *)
LoadSteam(
    Reset               := ResetController,
    Ts                  := Ts,
    ActualLoad          := load_demand,
    PressureBias        := GVL.HMI_PressureBias,
    UnitPressureSPInput := GVL.HMI_UnitPressureSPInput
);
load_output           := LoadSteam.LimitedLoadInstruction;
steam_setpoint        := LoadSteam.UnitPressureSetpoint;
load_sliding_pressure := LoadSteam.LoadSlidingPressure;

(* ---------- 3. 锅炉主控 ---------- *)
BoilerMaster(
    Reset             := ResetController,
    Ts                := Ts,
    MainSteamPressure := main_steam_pressure,
    SteamSetpoint     := steam_setpoint
);
boiler_setpoint := BoilerMaster.BoilerMasterCommand;

(* ---------- 4. 物理过程（本机五状态近似） ---------- *)
fuel_command := boiler_setpoint;
coal_flow := coal_flow + Ts * (fuel_command - coal_flow) / 2.0;

steam_target := 1064.0 + 3.5 * (coal_flow - 157.4);
main_steam_flow := main_steam_flow + Ts * (steam_target - main_steam_flow) / 3.8;

main_steam_pressure := main_steam_pressure
    + Ts * ( -0.28 * (main_steam_pressure - 23.7)
             + 0.048 * (coal_flow - 157.4)
             - 0.0072 * (main_steam_flow - 1064.0) );

waterwall_temp := waterwall_temp
    + Ts * ( -0.10 * (waterwall_temp - 425.0)
             + 0.104 * (coal_flow - 157.4)
             - 0.003 * (main_steam_flow - 1064.0) );

load_target := 349.0
    + 0.24 * (main_steam_flow - 1064.0)
    + 6.2 * (main_steam_pressure - 23.7);
true_load := true_load + Ts * (load_target - true_load) / 4.5;

IF coal_flow < 0.0 THEN coal_flow := 0.0; END_IF
IF main_steam_flow < 0.0 THEN main_steam_flow := 0.0; END_IF
IF main_steam_pressure < 0.0 THEN main_steam_pressure := 0.0; END_IF
IF waterwall_temp < 0.0 THEN waterwall_temp := 0.0; END_IF
IF true_load < 0.0 THEN true_load := 0.0; END_IF

(* ---------- 5. 报警：A-BOILER-CUT ---------- *)
A_BOILER_CUT      := BoilerMaster.AlarmPressureDeviation;
boiler_cut_margin := BoilerMaster.AlarmMargin;

(* ---------- 6. 危害与跳闸汇总 ---------- *)
H_WATERWALL := waterwall_temp > 475.0;
H_PRESSURE  := main_steam_pressure > 28.3;

alarm_any  := A_BOILER_CUT;
hazard_any := H_WATERWALL OR H_PRESSURE;
trip_any   := hazard_any;

IF H_WATERWALL AND H_PRESSURE THEN
    trip_type := 4;
ELSIF H_WATERWALL THEN
    trip_type := 1;
ELSIF H_PRESSURE THEN
    trip_type := 2;
ELSE
    trip_type := 0;
END_IF

(* ---------- 7. 心跳（先判断再自增） ---------- *)
HB_Timer(IN := NOT HB_Timer.Q, PT := T#1S);
IF HB_Timer.Q THEN
    IF Heartbeat >= 32000 THEN
        Heartbeat := 0;
    ELSE
        Heartbeat := Heartbeat + 1;
    END_IF
END_IF

(* ---------- 8. 对外发布 ---------- *)
NVL_M251_TO_MESE.BoilerMasterCommand := REAL_TO_INT(boiler_setpoint * 10.0);
NVL_M251_TO_MESE.Heartbeat           := Heartbeat;

GVL.MB_Reg[0]  := REAL_TO_INT(true_load * 10.0);
GVL.MB_Reg[1]  := REAL_TO_INT(load_output * 10.0);
GVL.MB_Reg[2]  := REAL_TO_INT(steam_setpoint * 10.0);
GVL.MB_Reg[3]  := REAL_TO_INT(load_sliding_pressure * 10.0);
GVL.MB_Reg[4]  := REAL_TO_INT(boiler_setpoint * 10.0);
GVL.MB_Reg[5]  := Heartbeat;
GVL.MB_Reg[6]  := REAL_TO_INT(waterwall_temp * 10.0);
GVL.MB_Reg[7]  := REAL_TO_INT(main_steam_pressure * 10.0);
GVL.MB_Reg[8]  := BOOL_TO_INT(A_BOILER_CUT);
GVL.MB_Reg[9]  := REAL_TO_INT(boiler_cut_margin * 10.0);
GVL.MB_Reg[10] := BOOL_TO_INT(H_WATERWALL) + 2 * BOOL_TO_INT(H_PRESSURE);
GVL.MB_Reg[11] := BOOL_TO_INT(alarm_any);
GVL.MB_Reg[12] := BOOL_TO_INT(hazard_any);
GVL.MB_Reg[13] := BOOL_TO_INT(trip_any);
GVL.MB_Reg[14] := trip_type;

InitDone := TRUE;
