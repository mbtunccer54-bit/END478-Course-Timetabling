"""
generate_presentation.py
Generates the END 478E project presentation as a .pptx file.
Run: python generate_presentation.py
"""

from pptx import Presentation
from pptx.util import Inches, Pt, Emu
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt
import os

PLOTS = "outputs/plots"
OUT = "outputs/END478_Presentation.pptx"

# ── Palette ────────────────────────────────────────────────────────────────────
NAVY   = RGBColor(0x1F, 0x38, 0x64)
GOLD   = RGBColor(0xC9, 0xA0, 0x2D)
WHITE  = RGBColor(0xFF, 0xFF, 0xFF)
LGRAY  = RGBColor(0xF2, 0xF2, 0xF2)
DKGRAY = RGBColor(0x40, 0x40, 0x40)
TEAL   = RGBColor(0x1F, 0x7A, 0x8C)

W = Inches(13.33)   # widescreen 16:9
H = Inches(7.5)

prs = Presentation()
prs.slide_width  = W
prs.slide_height = H
blank = prs.slide_layouts[6]   # completely blank


def add_slide():
    return prs.slides.add_slide(blank)


def rect(slide, left, top, width, height, fill=None, line=None):
    shape = slide.shapes.add_shape(1, left, top, width, height)
    shape.line.fill.background()
    if fill:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    else:
        shape.fill.background()
    if line:
        shape.line.color.rgb = line
        shape.line.width = Pt(1)
    else:
        shape.line.fill.background()
    return shape


def txbox(slide, text, left, top, width, height,
          size=18, bold=False, color=DKGRAY, align=PP_ALIGN.LEFT,
          italic=False, wrap=True):
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = wrap
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = text
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.italic = italic
    run.font.color.rgb = color
    return tb


def header_bar(slide, title, subtitle=None):
    """Navy top bar with title + optional gold subtitle."""
    rect(slide, 0, 0, W, Inches(1.3), fill=NAVY)
    txbox(slide, title,
          Inches(0.4), Inches(0.1), Inches(12.0), Inches(0.75),
          size=28, bold=True, color=WHITE)
    if subtitle:
        txbox(slide, subtitle,
              Inches(0.4), Inches(0.82), Inches(12.0), Inches(0.42),
              size=16, italic=True, color=GOLD)


def footer(slide, text="END 478E — Course Timetabling Optimization  |  Group"):
    rect(slide, 0, Inches(7.1), W, Inches(0.4), fill=NAVY)
    txbox(slide, text, Inches(0.3), Inches(7.12), Inches(12.5), Inches(0.35),
          size=10, color=WHITE)


def bullet_box(slide, items, left, top, width, height,
               size=17, title=None, title_color=NAVY):
    if title:
        txbox(slide, title, left, top, width, Inches(0.4),
              size=17, bold=True, color=title_color)
        top += Inches(0.38)
        height -= Inches(0.38)
    tb = slide.shapes.add_textbox(left, top, width, height)
    tf = tb.text_frame
    tf.word_wrap = True
    first = True
    for item in items:
        p = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        p.alignment = PP_ALIGN.LEFT
        run = p.add_run()
        run.text = item
        run.font.size = Pt(size)
        run.font.color.rgb = DKGRAY
        p.space_after = Pt(4)


def img(slide, path, left, top, width, height=None):
    if not os.path.exists(path):
        return
    if height:
        slide.shapes.add_picture(path, left, top, width, height)
    else:
        slide.shapes.add_picture(path, left, top, width)


def card(slide, left, top, width, height, bg=LGRAY, fill=None):
    rect(slide, left, top, width, height, fill=fill or bg)


# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 1 — Title
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=NAVY)
rect(sl, 0, Inches(2.8), W, Inches(2.2), fill=GOLD)

txbox(sl, "END 478E — Operations Research",
      Inches(1), Inches(1.0), Inches(11), Inches(0.7),
      size=22, color=WHITE, align=PP_ALIGN.CENTER)

txbox(sl, "Course Timetabling\nOptimization",
      Inches(0.5), Inches(2.85), Inches(12.3), Inches(1.6),
      size=44, bold=True, color=NAVY, align=PP_ALIGN.CENTER)

txbox(sl, "Mixed-Integer Linear Programming Approach",
      Inches(1), Inches(5.05), Inches(11), Inches(0.55),
      size=20, italic=True, color=GOLD, align=PP_ALIGN.CENTER)

txbox(sl, "İstanbul Teknik Üniversitesi  ·  June 13, 2026",
      Inches(1), Inches(5.7), Inches(11), Inches(0.5),
      size=16, color=WHITE, align=PP_ALIGN.CENTER)

txbox(sl, "Berkan Çetiner  ·  Mete Berk Tunçer",
      Inches(1), Inches(6.2), Inches(11), Inches(0.5),
      size=15, color=WHITE, align=PP_ALIGN.CENTER)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 2 — Problem Description
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Problem Description",
           "Assign every course section to a time slot and classroom — without conflicts")
footer(sl)

# 3 cards
card_w = Inches(3.8)
card_h = Inches(5.4)
tops   = Inches(1.5)

for i, (icon, ttl, lines) in enumerate([
    ("📚", "Scale",
     ["210 course sections", "34 classrooms (3 computer labs)", "9 weekly time slots",
      "~90 unique instructors"]),
    ("🎯", "Objectives",
     ["Maximize instructor preference satisfaction",
      "Minimize wasted room capacity",
      "Minimize rooms used",
      "Spread elective/graduate courses"]),
    ("⚙️", "Special Cases",
     ["Online courses → slot only (no room)",
      "Pool (Havuz) courses → slot only",
      "Enrollment > 188 → slot only",
      "Lab split: ISL 360E across 2 labs"]),
]):
    left = Inches(0.3) + i * (card_w + Inches(0.25))
    card(sl, left, tops, card_w, card_h, bg=WHITE)
    rect(sl, left, tops, card_w, Inches(0.5), fill=NAVY)
    txbox(sl, f"{icon}  {ttl}",
          left + Inches(0.1), tops + Inches(0.05), card_w - Inches(0.2), Inches(0.42),
          size=16, bold=True, color=WHITE)
    bullet_box(sl, ["• " + l for l in lines],
               left + Inches(0.15), tops + Inches(0.6),
               card_w - Inches(0.3), card_h - Inches(0.7), size=15)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 3 — Data Overview
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Data Overview", "Three source files — Offerings, Curriculum, Classrooms")
footer(sl)

stats = [
    ("210", "Course sections\n(C_001 … C_211)"),
    ("34",  "Classrooms\n(3 computer labs)"),
    ("9",   "Time slots\nMon–Fri, 9:30 & 14:30"),
    ("188", "Max room capacity\n(MSB 216)"),
    ("~24", "Slot-only offerings\n(online + havuz)"),
]
box_w = Inches(2.3)
box_h = Inches(1.8)
for i, (num, lbl) in enumerate(stats):
    left = Inches(0.35) + i * (box_w + Inches(0.2))
    card(sl, left, Inches(1.5), box_w, box_h, bg=NAVY)
    txbox(sl, num, left, Inches(1.6), box_w, Inches(0.85),
          size=40, bold=True, color=GOLD, align=PP_ALIGN.CENTER)
    txbox(sl, lbl, left, Inches(2.42), box_w, Inches(0.75),
          size=13, color=WHITE, align=PP_ALIGN.CENTER)

txbox(sl, "Time Slots",
      Inches(0.35), Inches(3.55), Inches(3), Inches(0.4),
      size=16, bold=True, color=NAVY)
slots = ["Mon 9:30", "Mon 14:30", "Tue 9:30", "Tue 14:30", "Wed 9:30",
         "Thu 9:30", "Thu 14:30", "Fri 9:30", "Fri 14:30"]
for j, s in enumerate(slots):
    bx = Inches(0.35) + j * Inches(1.4)
    card(sl, bx, Inches(4.0), Inches(1.3), Inches(0.55), bg=TEAL)
    txbox(sl, s, bx, Inches(4.02), Inches(1.3), Inches(0.5),
          size=12, bold=True, color=WHITE, align=PP_ALIGN.CENTER)

txbox(sl,
      "Instructor preferences: each section lists up to 3 preferred slots (pref_1, pref_2, pref_3). "
      "The model assigns every course to one of these preferred slots — no course is ever placed outside its preferences.",
      Inches(0.35), Inches(4.75), Inches(12.6), Inches(0.7),
      size=14, italic=True, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 4 — Model: Sets & Decision Variables
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Model Formulation — Sets & Decision Variables",
           "MILP with binary assignment variables + continuous split-share variables")
footer(sl)

# Sets column
card(sl, Inches(0.3), Inches(1.5), Inches(3.9), Inches(5.5), bg=WHITE)
rect(sl, Inches(0.3), Inches(1.5), Inches(3.9), Inches(0.48), fill=NAVY)
txbox(sl, "Sets", Inches(0.4), Inches(1.55), Inches(3.7), Inches(0.4),
      size=16, bold=True, color=WHITE)
sets_txt = [
    "I   — course sections (210)",
    "Iₛ  — slot-only courses (online/havuz)",
    "Iₗ  — split-eligible lab courses",
    "R   — classrooms (34)",
    "Rₗ  — computer labs (3)",
    "T   — time slots {1,…,9}",
    "Pᵢ  — preferred slots for course i",
]
bullet_box(sl, sets_txt, Inches(0.45), Inches(2.1), Inches(3.6), Inches(4.5), size=14)

# Variables column
card(sl, Inches(4.4), Inches(1.5), Inches(8.6), Inches(5.5), bg=WHITE)
rect(sl, Inches(4.4), Inches(1.5), Inches(8.6), Inches(0.48), fill=NAVY)
txbox(sl, "Decision Variables", Inches(4.5), Inches(1.55), Inches(8.4), Inches(0.4),
      size=16, bold=True, color=WHITE)

vars_data = [
    ("x_{i,r,t} ∈ {0,1}",
     "1 if course i is assigned to room r at slot t"),
    ("z_{i,t} ∈ {0,1}",
     "1 if slot-only course i is assigned to slot t (no room)"),
    ("y_{i,r,t} ≥ 0",
     "Number of students from course i in room r at slot t\n(only for split-eligible courses)"),
    ("u_{r,t} ∈ {0,1}",
     "1 if room r is occupied at slot t\n(links room use to assignments)"),
    ("o_{g,t} ≥ 0",
     "Soft overlap count: extra courses of group g at slot t\n(penalised in objective, not hard-forbidden)"),
]
for k, (var, desc) in enumerate(vars_data):
    top = Inches(2.1) + k * Inches(0.95)
    card(sl, Inches(4.5), top, Inches(8.3), Inches(0.85), bg=LGRAY)
    txbox(sl, var, Inches(4.6), top + Inches(0.05), Inches(2.8), Inches(0.38),
          size=15, bold=True, color=NAVY)
    txbox(sl, desc, Inches(7.5), top + Inches(0.05), Inches(5.2), Inches(0.75),
          size=13, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 5 — Model: Objective Function
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Model Formulation — Objective Function",
           "Four competing objectives combined into a weighted sum")
footer(sl)

# Main formula box
card(sl, Inches(0.3), Inches(1.5), Inches(12.7), Inches(1.15), bg=NAVY)
txbox(sl, "Minimize   F_combined = 10·F₁  +  1·F₂  +  5·F₃  +  2·F₄",
      Inches(0.5), Inches(1.6), Inches(12.3), Inches(0.9),
      size=24, bold=True, color=GOLD, align=PP_ALIGN.CENTER)

components = [
    ("F₁ — Preference Penalty", "10",
     "Σᵢ  w(pref_rank_i)   where  w(1)=0,  w(2)=1,  w(3)=3",
     "Minimises instructor dissatisfaction. A pref_3 assignment costs 3× more than pref_2."),
    ("F₂ — Capacity Waste", "1",
     "Σ_{i,r,t}  (capacity_r − used_seats_{i,r,t})  · x_{i,r,t}",
     "Penalises unused seats. Encourages right-sizing room assignments."),
    ("F₃ — Rooms Used", "5",
     "Σ_{r,t}  u_{r,t}",
     "Minimises the number of distinct room-slot pairs used across the week."),
    ("F₄ — Overlap Penalty (soft)", "2",
     "Σ_{g,t}  o_{g,t}",
     "Softly penalises graduate / same-semester elective courses sharing a slot."),
]
for k, (name, weight, formula, explain) in enumerate(components):
    top = Inches(2.85) + k * Inches(1.08)
    card(sl, Inches(0.3), top, Inches(12.7), Inches(1.0), bg=WHITE)
    card(sl, Inches(0.3), top, Inches(0.7), Inches(1.0), bg=NAVY)
    txbox(sl, weight, Inches(0.3), top + Inches(0.2), Inches(0.7), Inches(0.55),
          size=22, bold=True, color=GOLD, align=PP_ALIGN.CENTER)
    txbox(sl, name, Inches(1.1), top + Inches(0.05), Inches(3.5), Inches(0.38),
          size=14, bold=True, color=NAVY)
    txbox(sl, formula, Inches(1.1), top + Inches(0.43), Inches(5.8), Inches(0.5),
          size=12, italic=True, color=TEAL)
    txbox(sl, explain, Inches(7.1), top + Inches(0.15), Inches(5.7), Inches(0.72),
          size=13, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 6 — Hard Constraints (Part 1)
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Model Formulation — Hard Constraints (1 / 2)",
           "Every constraint must be satisfied in any feasible solution")
footer(sl)

constraints_1 = [
    ("C1", "One slot per course",
     "Σ_{r,t} x_{i,r,t} + Σ_t z_{i,t} = 1  ∀i",
     "Every course section is assigned to exactly one time slot."),
    ("C2", "Room–slot uniqueness",
     "Σᵢ x_{i,r,t} ≤ 1  ∀r,t",
     "At most one course may occupy a given room in a given slot."),
    ("C3", "Split demand coverage",
     "Σ_r y_{i,r,t} = enroll_i · x_{i,r,t}  ∀i∈Iₗ,t",
     "All enrolled students of a split course must be seated across its assigned rooms."),
    ("C4", "Room-type matching",
     "x_{i,r,t} = 0  if course i requires lab but r ∉ Rₗ (and vice versa)",
     "Lab courses go only into computer labs; regular courses go only into regular rooms."),
    ("C5", "Instructor no double-booking",
     "Σᵢ∈S(k) Σ_r x_{i,r,t} ≤ 1  ∀ instructor k, ∀t",
     "An instructor cannot teach two courses simultaneously."),
    ("C6", "Cohort separation",
     "Σᵢ∈cohort(p,s) (Σ_r x_{i,r,t} + z_{i,t}) ≤ 1  ∀t, ∀ (program p, semester s)",
     "Compulsory courses in the same program and semester must be in distinct slots."),
]
for k, (code, name, formula, desc) in enumerate(constraints_1):
    top = Inches(1.5) + k * Inches(0.95)
    card(sl, Inches(0.3), top, Inches(12.7), Inches(0.88), bg=WHITE)
    card(sl, Inches(0.3), top, Inches(0.65), Inches(0.88), fill=NAVY)
    txbox(sl, code, Inches(0.3), top + Inches(0.2), Inches(0.65), Inches(0.45),
          size=13, bold=True, color=GOLD, align=PP_ALIGN.CENTER)
    txbox(sl, name, Inches(1.05), top + Inches(0.04), Inches(2.6), Inches(0.35),
          size=13, bold=True, color=NAVY)
    txbox(sl, formula, Inches(1.05), top + Inches(0.42), Inches(5.5), Inches(0.42),
          size=11, italic=True, color=TEAL)
    txbox(sl, desc, Inches(6.8), top + Inches(0.14), Inches(6.0), Inches(0.62),
          size=12, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 7 — Hard Constraints (Part 2)
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Model Formulation — Hard Constraints (2 / 2)",
           "Room capacity, lab rules, and split logic")
footer(sl)

constraints_2 = [
    ("C7", "Preferred slots only",
     "x_{i,r,t} = 0  if t ∉ Pᵢ  ∀i,r,t",
     "A course can only be placed in one of its three instructor-preferred slots."),
    ("C9", "Graduate single-room",
     "Σ_r x_{i,r,t} ≤ 1  ∀i ∈ I_grad, ∀t",
     "Graduate courses cannot be split across rooms."),
    ("C10", "Lab courses in labs",
     "x_{i,r,t} = 0  ∀i ∈ I_lab, r ∉ Rₗ",
     "Computer-lab courses must be held only in computer labs."),
    ("C11", "Room-use link",
     "Σᵢ x_{i,r,t} ≤ M · u_{r,t}  ∀r,t",
     "u_{r,t} = 1 whenever room r is used at slot t (links F₃ objective)."),
    ("C12", "Max rooms per split",
     "Σ_r x_{i,r,t} ≤ MAX_ROOMS (=3)  ∀i ∈ Iₗ, ∀t",
     "A split course occupies at most 3 lab rooms simultaneously."),
    ("C13", "Only lab courses may split",
     "Σ_r x_{i,r,t} ≤ 1  ∀i ∉ Iₗ, ∀t",
     "Non-lab courses cannot be split — one course, one room."),
]
for k, (code, name, formula, desc) in enumerate(constraints_2):
    top = Inches(1.5) + k * Inches(0.95)
    card(sl, Inches(0.3), top, Inches(12.7), Inches(0.88), bg=WHITE)
    card(sl, Inches(0.3), top, Inches(0.65), Inches(0.88), fill=NAVY)
    txbox(sl, code, Inches(0.3), top + Inches(0.2), Inches(0.65), Inches(0.45),
          size=13, bold=True, color=GOLD, align=PP_ALIGN.CENTER)
    txbox(sl, name, Inches(1.05), top + Inches(0.04), Inches(2.6), Inches(0.35),
          size=13, bold=True, color=NAVY)
    txbox(sl, formula, Inches(1.05), top + Inches(0.42), Inches(5.5), Inches(0.42),
          size=11, italic=True, color=TEAL)
    txbox(sl, desc, Inches(6.8), top + Inches(0.14), Inches(6.0), Inches(0.62),
          size=12, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 8 — Implementation Details
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Implementation & Computational Details",
           "Python · PuLP · CBC solver — solved to optimality in 1.6 seconds")
footer(sl)

# Left: stack
left_items = [
    ("🐍 Python + PuLP",
     ["MILP modelling via PuLP library",
      "CBC (COIN-BC) open-source solver",
      "14,070 binary/continuous variables",
      "1,926 constraints"]),
    ("📦 Data Pipeline",
     ["3 source files with different encodings",
      "Curriculum join + enrollment normalization",
      "Per-section enrollment = total ÷ # sections",
      "Manual corrections applied (C_148: 60→55)"]),
    ("🔧 Special Handling",
     ["Slot-only: online & havuz (no physical room)",
      "C13 enforced: only ISL 360E can split",
      "C14 enforced: ≤2 ISS courses per slot (guideline §14)",
      "Preferred-slot-only restriction (C7)"]),
]
top_offset = Inches(1.5)
for ttl, items in left_items:
    card(sl, Inches(0.3), top_offset, Inches(6.2), Inches(1.65), bg=WHITE)
    rect(sl, Inches(0.3), top_offset, Inches(6.2), Inches(0.4), fill=NAVY)
    txbox(sl, ttl, Inches(0.4), top_offset + Inches(0.05), Inches(6.0), Inches(0.35),
          size=14, bold=True, color=WHITE)
    bullet_box(sl, ["• " + i for i in items],
               Inches(0.45), top_offset + Inches(0.45),
               Inches(5.9), Inches(1.1), size=13)
    top_offset += Inches(1.72)

# Right: solve stats box
card(sl, Inches(6.8), Inches(1.5), Inches(6.2), Inches(5.7), bg=WHITE)
rect(sl, Inches(6.8), Inches(1.5), Inches(6.2), Inches(0.48), fill=NAVY)
txbox(sl, "⚡ Solve Statistics", Inches(6.9), Inches(1.55), Inches(6.0), Inches(0.4),
      size=16, bold=True, color=WHITE)

solve_stats = [
    ("Status", "Optimal  ✓"),
    ("Solver", "CBC (open-source)"),
    ("Solve time", "1.6 seconds"),
    ("MIP gap", "0.0 %  (proven optimal)"),
    ("Variables", "14,070"),
    ("Constraints", "1,926"),
    ("Courses scheduled", "210 / 210"),
    ("Scenarios run", "6 (all optimal)"),
]
for j, (k, v) in enumerate(solve_stats):
    top = Inches(2.1) + j * Inches(0.59)
    bg = LGRAY if j % 2 == 0 else WHITE
    card(sl, Inches(6.85), top, Inches(6.1), Inches(0.56), bg=bg)
    txbox(sl, k, Inches(6.95), top + Inches(0.1), Inches(2.8), Inches(0.38),
          size=14, bold=True, color=NAVY)
    txbox(sl, v, Inches(9.8), top + Inches(0.1), Inches(3.0), Inches(0.38),
          size=14, color=DKGRAY, align=PP_ALIGN.RIGHT)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 9 — Results: Key Metrics
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Results — Key Performance Metrics",
           "combined_default scenario · α=10, β=1, γ=5, δ=2")
footer(sl)

kpis = [
    ("88.6%", "1st-choice\nsatisfaction"),
    ("100%",  "Cohort success\n(0 clashes)"),
    ("1.6 s", "Solve time\n(Optimal)"),
    ("73.1%", "Avg room\nutilization"),
    ("2",     "Split courses\n(ISL 360E only)"),
    ("210",   "Courses\nscheduled"),
]
bw = Inches(2.0); bh = Inches(2.1)
for i, (num, lbl) in enumerate(kpis):
    row = i // 3; col = i % 3
    left = Inches(0.4) + col * (bw + Inches(0.22))
    top  = Inches(1.55) + row * (bh + Inches(0.2))
    card(sl, left, top, bw, bh, bg=WHITE)
    rect(sl, left, top, bw, Inches(0.12), fill=GOLD)
    txbox(sl, num, left, top + Inches(0.2), bw, Inches(1.0),
          size=34, bold=True, color=NAVY, align=PP_ALIGN.CENTER)
    txbox(sl, lbl, left, top + Inches(1.15), bw, Inches(0.8),
          size=14, color=DKGRAY, align=PP_ALIGN.CENTER)

# Right side detail table
card(sl, Inches(6.75), Inches(1.55), Inches(6.25), Inches(5.5), bg=WHITE)
rect(sl, Inches(6.75), Inches(1.55), Inches(6.25), Inches(0.45), fill=NAVY)
txbox(sl, "Preference Breakdown", Inches(6.85), Inches(1.6), Inches(6.0), Inches(0.38),
      size=15, bold=True, color=WHITE)

pref_rows = [
    ("pref_1 (1st choice)", "88.6%", "186 / 210 courses"),
    ("pref_2 (2nd choice)", "10.5%", "22 / 210 courses"),
    ("pref_3 (3rd choice)", "1.0%",  "2 / 210 courses"),
    ("Rooms used",          "32",    "out of 34 available"),
    ("Capacity slack",      "2,106", "unused seats total"),
    ("Grad. overlap (F₄)",  "5",     "soft penalty, not hard violation"),
    ("Min room util.",      "2.4%",  "ISL 114E (1 student)"),
    ("Max room util.",      "100%",  "several full rooms"),
]
for j, (metric, val, note) in enumerate(pref_rows):
    top2 = Inches(2.1) + j * Inches(0.57)
    bg = LGRAY if j % 2 == 0 else WHITE
    card(sl, Inches(6.8), top2, Inches(6.15), Inches(0.55), bg=bg)
    txbox(sl, metric, Inches(6.9), top2 + Inches(0.08), Inches(2.6), Inches(0.38),
          size=13, color=DKGRAY)
    txbox(sl, val, Inches(9.5), top2 + Inches(0.08), Inches(1.0), Inches(0.38),
          size=13, bold=True, color=NAVY, align=PP_ALIGN.CENTER)
    txbox(sl, note, Inches(10.55), top2 + Inches(0.08), Inches(2.3), Inches(0.38),
          size=11, italic=True, color=TEAL)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 10 — Results: Scenario Trade-off
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Results — Scenario Trade-off Analysis",
           "Six scenarios solved; combined_default balances preference & capacity")
footer(sl)

img(sl, f"{PLOTS}/objective_pareto.png",
    Inches(0.2), Inches(1.4), Inches(8.3))

# Right annotations
card(sl, Inches(8.7), Inches(1.4), Inches(4.4), Inches(1.5), bg=WHITE)
rect(sl, Inches(8.7), Inches(1.4), Inches(4.4), Inches(0.4), fill=TEAL)
txbox(sl, "F1 — preference only", Inches(8.8), Inches(1.45), Inches(4.2), Inches(0.35),
      size=13, bold=True, color=WHITE)
txbox(sl, "94.3% first-choice, but\n5,898 wasted seats, 34 rooms",
      Inches(8.8), Inches(1.87), Inches(4.2), Inches(0.7), size=13, color=DKGRAY)

card(sl, Inches(8.7), Inches(3.05), Inches(4.4), Inches(1.5), bg=WHITE)
rect(sl, Inches(8.7), Inches(3.05), Inches(4.4), Inches(0.4), fill=TEAL)
txbox(sl, "F2 — capacity only", Inches(8.8), Inches(3.1), Inches(4.2), Inches(0.35),
      size=13, bold=True, color=WHITE)
txbox(sl, "Waste down to 2,076, but\nfirst-choice collapses to 37%",
      Inches(8.8), Inches(3.52), Inches(4.2), Inches(0.7), size=13, color=DKGRAY)

card(sl, Inches(8.7), Inches(4.7), Inches(4.4), Inches(1.9), bg=NAVY)
rect(sl, Inches(8.7), Inches(4.7), Inches(4.4), Inches(0.4), fill=GOLD)
txbox(sl, "★  combined_default  (chosen)", Inches(8.8), Inches(4.75), Inches(4.2), Inches(0.35),
      size=13, bold=True, color=NAVY)
txbox(sl, "88.6% first-choice\n2,106 wasted seats\n32 rooms  ·  1.6 s solve",
      Inches(8.8), Inches(5.17), Inches(4.2), Inches(1.1), size=14, bold=True, color=WHITE)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 11 — Results: Room Utilization Heatmap
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Results — Room × Slot Utilization Heatmap",
           "Green = low utilization · Red = fully packed · White = unused")
footer(sl)

img(sl, f"{PLOTS}/slot_room_heatmap.png",
    Inches(0.2), Inches(1.35), Inches(7.8), Inches(5.6))

bullet_box(sl,
    ["• Average utilization: 73.1%",
     "• Large rooms (MSB 216, MSB 101) fully packed",
     "• Small seminar rooms often underused",
     "• Fri 14:30 (slot 9) is the lightest slot",
     "• Tue 14:30 (slot 4) is the busiest slot",
     "• 2 rooms left completely unused (out of 34)"],
    Inches(8.2), Inches(1.55), Inches(4.9), Inches(5.0), size=15)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 12 — Results: Preference Satisfaction
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Results — Instructor Preference Satisfaction by Program",
           "Green = pref_1  ·  Orange = pref_2  ·  Red = pref_3")
footer(sl)

img(sl, f"{PLOTS}/preference_satisfaction.png",
    Inches(0.2), Inches(1.35), Inches(8.8))

bullet_box(sl,
    ["• 88.6% of all courses placed\n  in their 1st-choice slot",
     "• Only 2 courses (1.0%) placed\n  in 3rd-choice slot",
     "• Graduate programs (ISS, IKE…)\n  show lower pref_1 rates due to\n  many electives in few slots",
     "• IND and EFN: 100% pref_1",
     "• Weighted α=10 on F₁ drives\n  strong preference adherence"],
    Inches(9.2), Inches(1.6), Inches(3.9), Inches(5.0), size=14)

# ══════════════════════════════════════════════════════════════════════════════
# SLIDE 13 — Summary & Insights
# ══════════════════════════════════════════════════════════════════════════════
sl = add_slide()
rect(sl, 0, 0, W, H, fill=LGRAY)
header_bar(sl, "Summary & Key Insights", "")
footer(sl)

findings = [
    ("✅", "All 14 constraints satisfied",
     "Every hard constraint (room capacity, instructor conflicts, cohort separation, lab rules, ISS ≤2 per slot) is met in the final schedule."),
    ("⚡", "Solved to optimality in 1.6 seconds",
     "Despite 14,070 variables, CBC finds a proven optimal solution almost instantly — the model is well-structured."),
    ("🎯", "88.6% first-choice placement",
     "The weighted objective (α=10 on F₁) strongly favours instructor preferences while still balancing room efficiency."),
    ("🏛️", "Online & havuz courses are slot-only",
     "Online and pool (havuz) courses receive a time slot only — no physical room assignment needed for these offerings."),
    ("🔬", "C13 is critical",
     "Only ISL 360E (lab course) is allowed to split across rooms. Enforcing C13 prevents instructors from being double-booked across rooms."),
    ("📊", "combined_default dominates trade-off space",
     "The chosen scenario achieves the best F1 among capacity-efficient solutions — sitting on the Pareto frontier."),
]
bh2 = Inches(1.05)
for k, (icon, title, desc) in enumerate(findings):
    row = k // 2; col = k % 2
    left = Inches(0.3) + col * Inches(6.55)
    top  = Inches(1.5) + row * (bh2 + Inches(0.12))
    card(sl, left, top, Inches(6.35), bh2, bg=WHITE)
    rect(sl, left, top, Inches(0.6), bh2, fill=NAVY)
    txbox(sl, icon, left, top + Inches(0.25), Inches(0.6), Inches(0.5),
          size=20, align=PP_ALIGN.CENTER, color=GOLD)
    txbox(sl, title, left + Inches(0.7), top + Inches(0.05), Inches(5.5), Inches(0.35),
          size=14, bold=True, color=NAVY)
    txbox(sl, desc, left + Inches(0.7), top + Inches(0.42), Inches(5.5), Inches(0.58),
          size=12, color=DKGRAY)

# ══════════════════════════════════════════════════════════════════════════════
# Save
# ══════════════════════════════════════════════════════════════════════════════
os.makedirs("outputs", exist_ok=True)
prs.save(OUT)
print(f"Saved: {OUT}")
print(f"Slides: {len(prs.slides)}")
