# Sample material — kinetics, oscillation, optics, heat transfer

This bundled sample is illustrative. It contains planted defects of
the kinds the skill must catch: a wrong claimed value, a sign error
in a derivation chain, a wrong unit, substring-trap symbols, a
flattened-subscript ambiguity, an undefined symbol, and one
encoding-damaged formula.

## 1. Reaction kinetics

The rate constant follows the Arrhenius law

$$k = A \exp(-E_a/(R T))$$

where k is the reaction rate constant, A is the pre-exponential
factor, E_a is the activation energy, R is the gas constant, and
T is the absolute temperature. Units: k in 1/s; A in 1/s;
E_a in J/mol; R in J/(mol*K); T in K. The temperature range of the
study is T ∈ [200, 400].

For the worked example the paper uses A = 1.0×10^13, E_a = 50000,
R = 8.314 and T = 300, and reports k ≈ 37562 for these values.

A later paragraph rewrites the law as a chain:

$$k = A \exp(-E_a/(R T)) = A \exp(E_a/(R T))$$

## 2. Damped oscillator

The angular frequency of the oscillator is

$$\omega = \sqrt{k_s/m}$$

where ω is the angular frequency, k_s is the spring constant, and
m is the oscillating mass. Units: ω in 1/s; k_s in kg/s; m in kg.
With k_s = 200 and m = 0.5 the paper reports ω = 20.

## 3. Optics and heat transfer (substring traps)

Absorbance follows the Beer–Lambert law

$$A = \epsilon \cdot l \cdot c$$

where A is the absorbance, ε is the molar absorptivity, l is the
path length, and c is the molar concentration. Units:
A in dimensionless; ε in m^2/mol; l in m; c in mol/m^3.
With ε = 2.5×10^4, l = 0.01 and c = 4 the paper reports A = 1000.

Convective heat transfer uses a different A:

$$q = h A_s \Delta T$$

where q is the heat transfer rate, h is the heat transfer
coefficient, A_s is the surface area, and ΔT is the temperature
difference. Units: q in W; h in W/(m^2*K); A_s in m^2; ΔT in K.

Sensible heat uses a different c:

$$Q = m c_p \Delta T$$

where Q is the heat transferred and c_p is the specific heat
capacity at constant pressure. Units: Q in J; c_p in J/(kg*K).

## 4. Kinematics note (flattened subscripts)

A lab note records the velocity update in plain text:

v2 = v0 + a*t

with v0 = 3, a = 2 and t = 4, giving v2 = 11.

## 5. Pressure drop (one undefined symbol)

$$\Delta P = \zeta \frac{\rho v^2}{2}$$

where ΔP is the pressure drop, ρ is the fluid density, and v is
the flow velocity. Units: ΔP in Pa; ρ in kg/m^3; v in m/s.

## 6. Rheology (encoding-damaged formula)

The viscosity relation was copied from a damaged PDF extraction:

$$\eta = \tau / Î³$$

The surrounding text is intact, but the formula glyphs are not.
