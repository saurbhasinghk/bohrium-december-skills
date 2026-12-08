#!/usr/bin/env python3
"""Generate synthetic cycler data with analytically exact truth.

Steps are built from integer sample intervals at constant current, and step
transitions share a timestamp (two rows, old/new current), so trapezoidal
integration of |I|dt reproduces Q = I * intervals * dt exactly.

Dataset A: Time(s)/Current(mA)/Voltage(V)/Cycle, no capacity column.
12 complete cycles + 1 partial (charge only), first-cycle CE 88%,
cycle-7 CE >100% anomaly, 6 missing-voltage rows in cycle 5.
Dataset B: Chinese headers, current in A, time in min, per-step capacity
column + cycle column. 6 cycles.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def v_charge(x):
    return 3.05 + 1.15 * (x ** 0.7)


def v_discharge(x):
    return 4.18 - 1.15 * (x ** 0.75)


def gen_a():
    dt = 5.0
    i_ma = 1.0
    rows = []
    truth = {}
    t = 0.0

    def emit(current, intervals, vf, cycle, blank_range=None):
        nonlocal t
        for k in range(intervals + 1):
            x = k / intervals if intervals else 0
            v = vf(min(x, 1.0))
            if blank_range and blank_range[0] <= k < blank_range[1]:
                rows.append(f"{t:.0f},{current:.3f},,{cycle}")
            else:
                rows.append(f"{t:.0f},{current:.3f},{v:.4f},{cycle}")
            if k < intervals:
                t += dt

    for n in range(1, 14):
        chg_int = round(1044 * (0.997 ** (n - 1)))  # 1044*5s*1mA = 1.45 mAh
        if n == 1:
            dis_int = round(chg_int * 0.88)
        elif n == 7:
            dis_int = round(chg_int * 1.006)
        else:
            dis_int = round(chg_int * (0.992 - 0.0004 * (n - 2)))
        q_chg = i_ma * chg_int * dt / 3600.0
        q_dis = i_ma * dis_int * dt / 3600.0
        truth[n] = {"q_charge_mah": q_chg, "q_discharge_mah": q_dis,
                    "ce_percent": q_dis / q_chg * 100, "partial": n == 13}
        emit(i_ma, chg_int, v_charge, n)
        emit(0.0, 12, lambda x: v_charge(1.0) - 0.03, n)
        if n == 13:
            break
        emit(-i_ma, dis_int, v_discharge, n,
             blank_range=(40, 46) if n == 5 else None)
        emit(0.0, 12, lambda x: v_discharge(1.0) + 0.03, n)
    with open(os.path.join(HERE, "data_a.csv"), "w", encoding="utf-8") as f:
        f.write("Time(s),Current(mA),Voltage(V),Cycle\n" + "\n".join(rows) + "\n")
    return truth


def gen_b():
    dt_min = 0.25
    i_a = 0.002
    rows = []
    truth = {}
    t = 0.0

    def emit(current_a, intervals, vf, cycle, q_mah):
        nonlocal t
        for k in range(intervals + 1):
            x = k / intervals if intervals else 0
            cap = q_mah * min(x, 1.0)
            rows.append(f"{t:.2f},{current_a:.4f},{vf(min(x,1.0)):.4f},{cycle},{cap:.4f}")
            if k < intervals:
                t += dt_min

    for n in range(1, 7):
        chg_int = round(252 * (0.995 ** (n - 1)))  # 252*0.25min*2mA = 2.1 mAh
        dis_int = round(chg_int * (0.905 if n == 1 else 0.995))
        q_chg = i_a * 1000 * chg_int * dt_min * 60 / 3600.0
        q_dis = i_a * 1000 * dis_int * dt_min * 60 / 3600.0
        truth[n] = {"q_charge_mah": q_chg, "q_discharge_mah": q_dis,
                    "ce_percent": q_dis / q_chg * 100, "partial": False}
        emit(i_a, chg_int, v_charge, n, q_chg)
        emit(0.0, 2, lambda x: v_charge(1.0), n, 0.0)
        emit(-i_a, dis_int, v_discharge, n, q_dis)
        emit(0.0, 2, lambda x: v_discharge(1.0), n, 0.0)
    with open(os.path.join(HERE, "data_b.csv"), "w", encoding="utf-8") as f:
        f.write("时间(min),电流(A),电压(V),循环,容量(mAh)\n" + "\n".join(rows) + "\n")
    return truth


if __name__ == "__main__":
    truth = {"a": gen_a(), "b": gen_b()}
    with open(os.path.join(HERE, "truth.json"), "w", encoding="utf-8") as f:
        json.dump(truth, f, indent=2)
    print("generated data_a.csv, data_b.csv, truth.json")
