# Prints the concept-map SVG embedded in docs/user-guide/src/template.html (section #concepts).
# Boxes and arrows are placed by hand on a 1000x680 grid; edit here, then paste the output over the <svg class="concept-map"> block.
BOX = {  # id: (x, y, w, h, title, [sub lines], tone)
 'P':  (40, 30, 400, 62, 'Project', ['repositories · default loop · settings · its tasks and triggers'], 'plain'),
 'S':  (560, 30, 190, 62, 'Submit Run', ['a person describes the work'], 'plain'),
 'T':  (770, 30, 190, 62, 'Trigger', ['event → loop@version + repo'], 'plain'),
 'L':  (40, 160, 400, 62, 'Loop', ['a named delivery pipeline you design in Studio'], 'design'),
 'LV': (40, 255, 400, 62, 'Loop version', ['name@version · published once, never changes'], 'design'),
 'N':  (40, 350, 400, 62, 'Node', ['one step in the graph, joined to others by edges'], 'design'),
 'AN': (40, 455, 125, 70, 'Agent node', ['an AI agent', 'does the work'], 'design'),
 'XN': (177, 455, 125, 70, 'Action node', ['fixed code: checks,', 'PR, merge'], 'design'),
 'LN': (315, 455, 125, 70, 'Loop node', ['runs another', 'published loop'], 'design'),
 'AD': (40, 565, 125, 78, 'Agent', ['prompt · model', 'provider · skills', 'tools'], 'design'),
 'CN': (177, 565, 125, 78, 'Catalog node', ['the action’s code', 'in Git'], 'design'),
 'TK': (560, 160, 400, 62, 'Task', ['the work: description, repository, loop@version'], 'run'),
 'R':  (560, 255, 400, 62, 'Run', ['one attempt at the task (a requeue is another run)'], 'run'),
 'PN': (560, 350, 400, 62, 'Pin', ['frozen copy of the loop version and everything it uses'], 'run'),
 'C':  (560, 455, 400, 70, 'Cycle', ['one pass through the pinned graph,', 'held by a worker inside the run’s sandbox'], 'run'),
 'ST': (560, 565, 400, 78, 'Step', ['one node as it ran: status, logs, output, commit', 'listed under a run’s Execution Steps'], 'run'),
}
# (path points, chip text, chip x, chip y, dashed)
LINKS = [
 ([(240, 92), (240, 160)], 'default loop', 240, 126, False),
 ([(655, 92), (655, 160)], 'creates', 655, 126, False),
 ([(865, 92), (865, 160)], 'each firing creates', 865, 126, False),
 ([(240, 222), (240, 255)], 'published as', 240, 238, False),
 ([(240, 317), (240, 350)], 'a graph of', 240, 333, False),
 ([(102, 412), (102, 455)], None, 0, 0, False),
 ([(239, 412), (239, 455)], 'each is one of', 239, 433, False),
 ([(377, 412), (377, 455)], None, 0, 0, False),
 ([(102, 525), (102, 565)], 'runs', 102, 545, False),
 ([(239, 525), (239, 565)], 'runs', 239, 545, False),
 ([(440, 490), (458, 490), (458, 310), (440, 310)], None, 0, 0, True),
 ([(760, 222), (760, 255)], 'one or more', 760, 238, False),
 ([(760, 317), (760, 350)], 'cut as it starts', 760, 333, False),
 ([(760, 412), (760, 455)], 'one or more', 760, 433, False),
 ([(760, 525), (760, 565)], 'one per node run', 760, 545, False),
 ([(560, 191), (500, 191), (500, 266), (440, 266)], 'names', 500, 228, False),
 ([(560, 381), (520, 381), (520, 290), (440, 290)], 'freezes', 520, 336, False),
 ([(560, 604), (490, 604), (490, 381), (440, 381)], 'executes', 490, 500, False),
]

def esc(t): return t.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')

def box(x, y, w, h, title, subs, tone):
    out = [f'<rect class="cm-box cm-box--{tone}" x="{x}" y="{y}" width="{w}" height="{h}" rx="10"/>']
    cx = x + w / 2
    out.append(f'<text class="cm-title" x="{cx}" y="{y + 24}" text-anchor="middle">{esc(title)}</text>')
    for i, s in enumerate(subs):
        out.append(f'<text class="cm-sub" x="{cx}" y="{y + 42 + i * 15}" text-anchor="middle">{esc(s)}</text>')
    return '\n'.join(out)

def link(points, chip, cx, cy, dashed):
    d = 'M ' + ' L '.join(f'{px} {py}' for px, py in points)
    cls = 'cm-line cm-line--dashed' if dashed else 'cm-line'
    out = [f'<path class="{cls}" d="{d}" marker-end="url(#cm-arrow)"/>']
    if chip:
        w = 9 + len(chip) * 6.2
        out.append(f'<rect class="cm-chip" x="{cx - w / 2:.1f}" y="{cy - 9}" width="{w:.1f}" height="18" rx="9"/>')
        out.append(f'<text class="cm-chip-text" x="{cx}" y="{cy + 4}" text-anchor="middle">{esc(chip)}</text>')
    return '\n'.join(out)

parts = ['<svg class="concept-map" viewBox="0 0 1000 690" role="img" aria-labelledby="cm-title cm-desc" xmlns="http://www.w3.org/2000/svg">',
 '<title id="cm-title">How projects, tasks, loops, nodes, agents, runs, pins, cycles and steps relate</title>',
 '<desc id="cm-desc">A project, a person using Submit Run, or a trigger firing creates a task. The task names an exact loop version. '
 'A loop is published as immutable loop versions; each is a graph of nodes, and a node is an agent node (which runs an agent), an action node (which runs a catalog node) or a loop node (which runs another loop version). '
 'Each task has one or more runs; a run cuts a pin, a frozen copy of the loop version, as it starts; the pin runs as one or more cycles; each cycle records one step per node it executes.</desc>',
 '<defs><marker id="cm-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path class="cm-arrowhead" d="M 0 0 L 10 5 L 0 10 z"/></marker></defs>',
 '<rect class="cm-panel" x="25" y="140" width="430" height="520" rx="14"/>',
 '<rect class="cm-panel" x="545" y="140" width="430" height="520" rx="14"/>',
 '<text class="cm-panel-label" x="40" y="655">DESIGN · STUDIO &amp; REGISTRY</text>',
 '<text class="cm-panel-label" x="560" y="655">EACH PIECE OF WORK</text>']
# Lines first so boxes and chips draw over them.
parts += [link(*l) for l in LINKS]
parts += [box(*b) for b in BOX.values()]
parts.append('<text class="cm-legend" x="500" y="676" text-anchor="middle">Dashed: a loop node runs another loop version</text>')
parts.append('</svg>')
print('\n'.join(parts))

