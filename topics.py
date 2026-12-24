"""Work out what an assignment is about when its title does not say."""
import re

from rank import STOP

# Words that describe the paperwork, not the subject.
ADMIN = set("""answer answers assigned assignment assignments attach attached attempt attempts available book browser
canvas chapter class click complete completed course credit deadline directions document docx due each enter essay
every exam exercise exercises extra file files final find finish following format friday grade graded grading group
hand handwritten here homework hour hours hw include instructions instructor lab late lecture link lockdown make
midnight midterm minutes module monday name neatly note notes number online open page pages paper pdf photo pm point
points post practice prepare problem problems professor project question questions quiz read reading remember required
review rubric saturday scan section see set sheet show single start student students submission submit submitted
sunday syllabus take template textbook thursday time today tomorrow tuesday turn turned type unit upload video view
watch wednesday week work worksheet write written zip pre able describe describing end tell give feedback
access accommodations activities activity aleks attempts board bring calculator cengage chatgpt covers draft essay even
expectations hill integrity introduce initial knewton learning learnsmart mastering mcgraw mylab mystatlab navigation
objective objectives odd office participation pearson peer person phones plagiarism policy portal postlab prelab
proposal replies reply report response rough scantron smartbook unlimited vhl webassign welcome yourself zybooks
actividades capítulo capítulos discusión ensayo examen lección página páginas prueba tarea unidad""".split())


def topic_words(text, limit=6, skip=""):
    """First few words that could name a subject, or "" if there are none.

    skip holds words that say nothing new, such as the course name.
    """
    ignore = STOP | ADMIN | set(re.findall(r"\w+", skip.lower()))
    out, seen = [], set()
    for sentence in re.split(r"[.!?;:]\s+", text):
        words = [w for w in re.findall(r"[^\W\d_][\w'+#-]*", sentence)
                 if (len(w) > 2 or len(w) == 2 and w.isupper()) and w.lower() not in STOP]
        useful = [w for w in words if w.lower() not in ignore and not re.fullmatch(r"[A-Z]+\d+", w)]
        if len(useful) * 2 < len(words):
            continue  # mostly instructions
        for w in useful:
            if w.lower() not in seen:
                seen.add(w.lower())
                out.append(w)
    return " ".join(out[:limit])
