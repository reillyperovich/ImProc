# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Reilly J. Perovich
"""Conversion of one source file, and the worker processes of `convert` (--jobs N, convert.jobs).

convert_file() converts the series of one source file. The command line calls it directly for one job (the
default) and every worker process calls it for more than one, so both run the same code: the same checks, the same
records, the same lines for run.log. It reports through events and writes no shared file itself.

With more than one job, run_jobs() gives each worker process one source file at a time. A worker has its own Java
virtual machine and writes only what belongs to its file (the OME-TIFF, the sidecars and the conversion record of
each series). The parent process is the only writer of run.log, source_hashes.csv and the run manifest: it takes
the events of the files in the order of the catalogue, whatever the order in which the workers finish, so the
counts, the lines and the rows are those of a run with one job.

Events (tuples), in the order in which one job produces their effects:
    ("log", time, text)     a line for run.log, with the time at which it was made
    ("skip", n)             n series already done
    ("second", status)      the second-decode status of one series that is ok or already done
    ("hash", row)           a source file hashed in this run: path, bytes, mtime, sha256 (a row of source_hashes.csv)
    ("source", row)         what lmproc/complete.py found for the source file (a row of source_checks.csv)
    ("ok",)                 one series converted and verified
    ("retried",)            that series passed when it was converted once more, after the Java heap ran out
    ("fail", n)             n series failed or not verified
"""
from __future__ import annotations

import datetime as dt
import json
import multiprocessing as mp
import os
import time
from multiprocessing.connection import wait

from improc import provenance as _prov

from . import complete
from .czi_names import MOVED, parts_not_read
from .czi_photos import cut_photo
from .czi_tiles import PICTURES
from .source_change import SourceChanged, Unchanged, changed_since_catalog, not_compared_line, other_image

# Called in every worker process before its Java virtual machine starts (a function of a module that the worker
# can import, or None). The tests use it to replace the reader and the conversion; a run leaves it None.
worker_init = None

# Java heap that building the metadata of ONE series is expected to need at its peak, per character of the OME-XML
# of the whole source file (convert.single_image_metadata parses that text for every series). Measured: about 50
# to 110 bytes per character as the sum of the peaks of the heap pools, an upper estimate.
HEAP_BYTES_PER_CHARACTER = 100
MOST_ON_WINDOWS = 31                              # Windows waits for 63 handles at once, and each worker process has two (known issue 532)
HEAP_JOBS = "with --jobs N (convert.jobs), N times jvm_heap must fit the memory of the computer."
HEAP_RETRY_PASSED = "  (after a retry for Java heap)"
HEAP_RECORD_KEPT = (" The output of an earlier conversion and its conversion.json are left as they are; this "
                    "failure is in run.log only.")
# Exit codes of a process that Ctrl+C has stopped: 130 from _worker, -2 (SIGINT) from Linux and macOS and
# STATUS_CONTROL_C_EXIT from Windows when it comes before _worker has begun
STOPPED = (130, -2, 0xC000013A)
WAIT_FOR_JAVA = 5                                 # seconds in which a worker leaves its end to Java (_worker)


def metadata_heap(characters: int) -> tuple:
    """(expected peak of Java heap in bytes while the metadata of one series is built, suggested jvm_heap in whole
    GiB) for a source file whose OME-XML has `characters` characters. The suggestion is twice the peak, rounded
    up: a rule of thumb, since the heap also holds the reader, planes and what is not yet collected."""
    peak = int(characters) * HEAP_BYTES_PER_CHARACTER
    return peak, max(1, -(-2 * peak // 2 ** 30))


def heap_advice(characters, largest_heap: int) -> str:
    """What to do about a Java heap that ran out; the end of the ERROR line of a series that failed for it twice.
    The value of the rule is named when it is more than the heap of this run."""
    if characters:
        gib = metadata_heap(characters)[1]
        if largest_heap and gib * 2 ** 30 > largest_heap:
            return (f"Raise jvm_heap in the configuration to at least {gib}g (2 x {characters:,} characters x "
                    f"{HEAP_BYTES_PER_CHARACTER} bytes, rounded up to whole GiB) and run again; {HEAP_JOBS}")
    return f"Raise jvm_heap in the configuration and run again; {HEAP_JOBS}"


def heap_warning(path: str, characters, largest_heap: int, jvm_heap) -> str:
    """The WARNING line for a source file whose metadata is not expected to fit the Java heap, or "" when it is
    expected to fit or the length or the heap is not known."""
    if not characters or not largest_heap:
        return ""
    peak, gib = metadata_heap(characters)
    if peak <= largest_heap:
        return ""
    return (f"WARNING {path}: the OME-XML of this file has {characters:,} characters; building the metadata of one "
            f"series is expected to need up to about {peak / 2 ** 20:.0f} MiB of Java heap "
            f"({HEAP_BYTES_PER_CHARACTER} bytes per character), more than the largest heap of the JVM "
            f"({largest_heap / 2 ** 20:.0f} MiB; jvm_heap: {jvm_heap}). Series of this file may fail with "
            f"java.lang.OutOfMemoryError. Set jvm_heap to at least {gib}g (2 x {characters:,} characters x "
            f"{HEAP_BYTES_PER_CHARACTER} bytes, rounded up to whole GiB); {HEAP_JOBS} The conversion goes on.")


def check_source(path: str) -> dict:
    """complete.check(path); a file that cannot be read here is "not checked" (opening it will name the error)."""
    try:
        return complete.check(path)
    except OSError as e:
        return {"outcome": complete.NOT_CHECKED, "reason": f"the file could not be read: {e}"[:300],
                "missing_bytes": None, "zero_bytes_at_end": 0, "warning": "", "file": path}


def refuse_source(path: str, records: list, found: dict, versions: dict, made_from_it, emit, log,
                  suspect: bool = False, move_pictures=None) -> None:
    """No series of an incomplete source file is converted; each is counted as failed.

    An output that an earlier run made from this same incomplete file can hold wrong planes, although its record says
    "ok" (up to 1.3.0 nothing asked whether the file was complete): it is moved to _superseded/. So is the output of
    another source file or series whose name the catalogue gave to this one: its record would show this series as
    converted. An output that was made from another state of the file is left as it is.

    made_from_it(row): whether the output under the name of the series was made from the file as it is now.
    suspect: the file can be incomplete and convert.on_suspect_source is "refuse"; `records` are then the series without
    an output that is accepted, and made_from_it says which outputs are not the file that was verified.
    move_pictures(row): moves the pictures and tables that were made of an output which is moved to _superseded/, before the end of the file."""
    from .convert import (STATUS_REFUSED_SOURCE, STATUS_REFUSED_SUSPECT, is_of_another_series, was_not_moved,
                          write_refusal_record)
    reason = (f"the source file may be incomplete: {found['warning']}" if suspect else
              complete.why_not(found["reason"]))
    whole = complete.ANOTHER_COPY in reason
    aside, held, kept = [], [], 0                 # aside, held: (name, what the output is)
    for r in records:
        other = is_of_another_series(r)
        got = write_refusal_record(r, reason, found, versions, set_aside=other or was_not_moved(r) or made_from_it(r),
                                   status=STATUS_REFUSED_SUSPECT if suspect else STATUS_REFUSED_SOURCE)
        what = ("this output is the image of another source file or series" if other else
                "this output is not the file that was verified" if suspect else
                f"an earlier run made this output from {'this' if whole else 'the incomplete'} file, so planes can be wrong")
        if got == "set aside":
            if move_pictures:
                move_pictures(r)
            # its pictures follow at the end of the file (pictures_moved), with their own line in the log (known issue 448)
            aside.append((f"{r['out_folder']}/{r['out_base']}", what + "; it is now in _superseded/"))
        elif got == "held":
            held.append((f"{r['out_folder']}/{r['out_base']}", what))
        kept += got == "kept"
    emit("fail", len(records))
    copy_again = "" if whole else "Copy the file again from where it was first saved and compare the two. "
    log(f"ERROR {path}: {reason}. {len(records)} series not converted. {copy_again}" + (
            "If the file is whole, convert it once with convert.on_suspect_source: convert (--match selects it); later "
            "runs then leave its outputs as they are" if suspect else
            "convert.on_incomplete_source: convert converts it all the same" if whole else
            "If no complete file exists, convert.on_incomplete_source: convert converts what is there, unless the step catalog calls the file unreadable"))
    for name, what in aside:
        log(f"SET ASIDE {name}: {what}")
    for name, what in held:
        log(f"WARNING {name}: {what}, and it could "
            "not be moved to _superseded/ (is it open in another program?). Its record no longer says ok; do not use it")
    if kept:
        log(f"{kept} output(s) of an earlier conversion of {path} are left as they are: they were not made from the file "
            "as it is now, or their records do not show from which file")


def refuse_photo(row: dict, reason: str, found: dict, versions: dict, emit, log) -> None:
    """A photo of a slide of which Bio-Formats gives a part only (lmproc/czi_photos.py) is not written, and counted as failed. What an earlier
    version made of it is moved to _superseded/."""
    from .convert import STATUS_REFUSED_PHOTO, write_refusal_record
    got = write_refusal_record(row, reason, found, versions, set_aside=True, status=STATUS_REFUSED_PHOTO)
    emit("fail", 1)
    log(f"ERROR {row['out_folder']}/{row['out_base']}: {reason}. No image is made of this photo; the other images of the file are converted. "
        "ZEN shows the whole photo"
        + ("; the picture that an earlier version made is now in _superseded/" if got == "set aside" else
           "; the picture that an earlier version made could not be moved to _superseded/ (is it open in another program?). Do not use it"
           if got == "held" else ""))


def keep_error(row: dict, error: str, versions: dict, log, step: str | None = None) -> None:
    """convert.record_error for a series that failed; when the record cannot be written, run.log says it."""
    from .convert import record_error
    try:
        record_error(row, error[:500], versions, step)
    except Exception as e:                        # a full disk, a folder without write access
        log(f"ERROR {row.get('out_base')}: conversion.json could not be written: {e!r}"[:400]
            + "; the tables give this series as not run, or with an earlier error")


def convert_file(path: str, records: list, force: bool, cfg: dict, versions: dict, hcache: dict, emit) -> None:
    """Convert the series `records` (catalogue rows, in order) of the source file `path`.

    emit(*event) receives the events listed in the module text. hcache maps (path, bytes, mtime) to the SHA-256 of
    a source file; a file hashed here is added to it and reported with a "hash" event."""
    from . import bf
    from . import convert as cv
    from .bf import Source
    from .convert import (RESUME_ADOPTED, RESUME_CHANGED, RESUME_COLOUR_CHANNELS, RESUME_CUT_AT_ZERO, RESUME_IN_DOUBT, RESUME_LATE_DATE, RESUME_NEW_PART, RESUME_NO_HASH,
                          RESUME_NO_TIMES, RESUME_OTHER_NAMES, RESUME_VSI_CHANNELS, RESUME_OTHER_SERIES, RESUME_PIXEL_SIZE, RESUME_PROJECTION, RESUME_SETTING, RESUME_SOURCE_CHANGED,
                          convert_series, file_sha256, pixel_size_wrong, size_setting_changed, recorded_output_sha256,
                          recorded_second_decode, recorded_sources, resume_state,
                          second_decode_status, set_aside_pictures, source_state)

    def log(text):
        emit("log", dt.datetime.now(), text)

    earlier_pictures = [0, 0]                     # images, files moved aside
    asked = set()                                 # ids of the rows whose pictures were moved, or named because they could not be

    def move_pictures(r):
        """The pictures and tables of an earlier conversion of this series go to _superseded/; those that stay are named."""
        asked.add(id(r))
        try:
            moved, held = set_aside_pictures(r, cfg)
        except Exception as e:                    # never the end of a conversion that is good
            bf.stop_if_jvm_gone()
            moved, held = 0, [f"{type(e).__name__}: {e}"]
        earlier_pictures[0] += bool(moved)
        earlier_pictures[1] += moved
        if held:
            log(f"WARNING {r['out_folder']}/{r['out_base']}: {len(held)} picture(s) or table(s) of the earlier conversion could not be "
                f"moved to _superseded/ (open in another program?): {', '.join(held)}. Do not use them")
        return True

    def pictures_moved():
        """At the end of the file. Beside a record that is not "ok" no picture stays under the name of the image: the OME-TIFF that it shows is in
        _superseded/, too, and `render` and `analyse`, which moved it up to 1.4.1, may never be run after a failure (KNOWN_ISSUES 271)."""
        for r in records:
            if id(r) not in asked and cv.recorded_conversion(r)[0] not in (None, "ok"):
                move_pictures(r)
        if earlier_pictures[0]:
            log(f"{path}: {earlier_pictures[1]} picture(s) and table(s) of the earlier conversion of {earlier_pictures[0]} image(s) are "
                "moved to _superseded/, because these images were not accepted, or converted again. The steps render and analyse make "
                "new ones, and report writes the tables again")

    read_now = set()                              # what --force has read here: it trusts no digest of an earlier run

    def digest(f):
        """SHA-256 of a source file; read once per run, and not again in later runs while size and time stay. With
        --force the file is read in any case: it can have been replaced by one of the same size and time."""
        st = os.stat(f)
        k = (f, st.st_size, st.st_mtime)
        if k not in hcache or (force and k not in read_now):
            hcache[k] = file_sha256(f)
            read_now.add(k)
            emit("hash", dict(path=f, bytes=st.st_size, mtime=st.st_mtime, sha256=hcache[k]))
        return hcache[k]

    def known(f, size, mtime):
        k = (f, size, mtime)
        return hcache.get(k) if not force or k in read_now else None

    def wrong_size_stays(r):
        """An image with a wrong pixel size that cannot be made again, because its source file is not there or was refused, is named at the end of the
        step (cli.py), and its record says it, too (convert.record_wrong_pixel_size)."""
        wrong = pixel_size_wrong(r)
        if wrong:
            try:
                cv.record_wrong_pixel_size(r, wrong)
            except (OSError, ValueError) as e:
                log(f"WARNING {r['out_folder']}/{r['out_base']}: {wrong}; that could not be written into its record: {e!r}"[:600])

    # Is the source file complete? Asked before Bio-Formats opens it, which can give zeros for bytes that are not there
    # (lmproc/complete.py).
    found = check_source(path)
    emit("source", dict(path=path, series=len(records), outcome=found["outcome"], reason=found["reason"],
                        missing_bytes=found["missing_bytes"], zero_bytes_at_end=found["zero_bytes_at_end"],
                        warning=found["warning"]))
    if found["outcome"] == complete.INCOMPLETE:
        if ((cfg.get("convert") or {}).get("on_incomplete_source", "refuse")) == "refuse":
            refuse_source(path, records, found, versions, lambda r: source_state(r, known, digest)[0] == "same", emit, log,
                          move_pictures=move_pictures)
            for r in records:                     # an output of the whole file stays, and can be of an earlier version
                wrong_size_stays(r)
            pictures_moved()
            return
        log(f"WARNING {path}: {complete.why_not(found['reason'])}. It is converted all the same "
            "(convert.on_incomplete_source: convert); planes can be black, scrambled or missing" + (
                ", and an output can hold another image than its name says" if path.lower().endswith(".vsi") else ""))
    elif found["warning"]:
        log(f"WARNING {path}: {found['warning']}" + ("" if found["warning"].startswith(MOVED) else ". Compare the file with the one that the microscope saved"))
    # a file that can be incomplete, and a configuration that does not convert such files
    refuse_suspect = (found["outcome"] in complete.TO_LOOK_AT
                      and (cfg.get("convert") or {}).get("on_suspect_source", "convert") == "refuse")

    def not_accepted(r, why):
        """An output with an "ok" record that is not taken as done is named, never passed over. The file is moved
        aside and the record says so before the new conversion: if that fails or the run is stopped, no table shows
        the series as converted (KNOWN_ISSUES 52)."""
        try:
            moved = cv.write_not_accepted_record(r, why, versions)
            where = f"is moved to {moved}" if moved else "was not there to move"
        except OSError as e:
            where = f"could not be moved to _superseded/ ({e!r})"[:300]
        log(f"NOT ACCEPTED AS DONE {r['out_folder']}/{r['out_base']}: {why}; converted again, the present file {where}")
        if cv.TWO_SOURCES in why:
            log(f"WARNING {r['out_folder']}/{r['out_base']}: two source files have this output name, {why.rpartition(cv.TWO_SOURCES + ': ')[2]} and {r['path']}. The image of "
                "the first is replaced by that of the second. When both are wanted, put both folders into `sources` of one run, which gives them two names, or give each run an "
                "output_root of its own")
        elif cv.SOURCE_AWAY in why:
            log(f"WARNING {r['out_folder']}/{r['out_base']}: the image that had this output name was made of {why.rpartition(cv.SOURCE_AWAY + ': ')[2]}, which is not there now. When that "
                f"is another image and not an earlier state of {r['path']} (a disk that is not connected, for example), the image in _superseded/ can be the only one of it: keep it, "
                "connect the disk and run again. The two then get two names")
        if why.startswith((RESUME_PIXEL_SIZE, RESUME_IN_DOUBT, RESUME_COLOUR_CHANNELS, RESUME_CUT_AT_ZERO, RESUME_OTHER_NAMES, RESUME_VSI_CHANNELS, RESUME_NEW_PART, RESUME_SETTING)):
            move_pictures(r)                      # they show the fault; now, because the new conversion can fail or be stopped

    def cut_as_recorded(r, state, text):
        """cut_photo for an output that is taken as done, by the size in its record, which holds for the file as it was converted."""
        rec = cv.recorded_conversion(r)[1].get("series_info") or {}
        try:
            if state == "same" or not recorded_sources(r):
                return cut_photo(path, rec)
        except OSError as e:
            text = str(e)
        if rec.get("name") in PICTURES and path.lower().endswith(".czi"):       # the source file is not there: what was made of it stays
            log(f"WARNING {r['out_folder']}/{r['out_base']}: whether this photo of a slide is whole could not be checked: {text}"[:500])
        return ""

    def new_part(r):
        """The name of a file of the same recording that is beside a .czi now and was not read with it when this output was made, or "". A file that was
        only renamed since is none."""
        was = recorded_sources(r)
        try:
            return next((os.path.basename(p) for p in parts_not_read(path, list(was)) if digest(p) not in {sha for _, sha in was.values()}), "")
        except OSError:
            return ""

    rows, refused, photos = [], [], 0             # refused: (row, why there is no output to accept); photos: refused now as cut photos
    unproven = []                                 # (row, why) of the outputs that nothing shows to be wrong: see below
    not_read = {}                                 # why -> names of outputs taken as done whose source file is there and cannot be read
    before = {id(r): recorded_output_sha256(r) for r in records}     # of the OME-TIFF from which the present pictures were made
    for r in records:
        # --force asks the same questions of the present output: it converts a good one again too, but one that is not
        # the image of this series, or not the file that was verified, must not stay with its "ok" record when the
        # new conversion does not pass (KNOWN_ISSUES 59)
        done, why = resume_state(r, cfg.get("output_root"))
        if not done and why.startswith((RESUME_NO_HASH, RESUME_PROJECTION, RESUME_COLOUR_CHANNELS, RESUME_CUT_AT_ZERO, RESUME_IN_DOUBT, RESUME_OTHER_NAMES, RESUME_VSI_CHANNELS,
                                        RESUME_LATE_DATE, RESUME_NO_TIMES)):
            wrong = pixel_size_wrong(r)                          # resume_state gives one reason only; a wrong size is named beside it
            if wrong:
                state, text = source_state(r, known, digest)     # when the file was replaced since, the size was compared with that of another image
                why = f"{why}; {text if state == 'changed' else wrong}"
        if done:
            state, text = source_state(r, known, digest)
            wrong = pixel_size_wrong(r)
            if state == "changed":
                done, why = False, text
            elif wrong and (state == "same" or not recorded_sources(r)):
                done, why = False, wrong
            elif wrong:
                wrong_size_stays(r)
            if done:
                cut = cut_as_recorded(r, state, text)
                if cut:
                    refuse_photo(r, cut, found, versions, emit, log)
                    move_pictures(r)
                    photos += 1
                    continue
            part = new_part(r) if done and path.lower().endswith(".czi") else ""
            if part:
                done, why = False, f"{RESUME_NEW_PART}: {part}"
            setting = str((cfg.get("convert") or {}).get("on_pixel_size_mismatch", "refuse"))
            other = (size_setting_changed(cv.recorded_conversion(r)[1], setting)
                     or state == "same" and cv.damage_setting_changed(cv.recorded_conversion(r)[1], str((cfg.get("convert") or {}).get("on_incomplete_source", "refuse")),
                                                                     bool((cfg.get("second_decoder") or {}).get("enabled", True)))) if done else ""
            if other:                             # with `refuse`, too: the new conversion is then not verified, and the accepted image goes to _superseded/ (known issue 586)
                done, why = False, other
        if done and force and not refuse_suspect:
            rows.append(r)
            continue
        if done and why.startswith(RESUME_ADOPTED):
            log(f"ACCEPTED AS DONE {r['out_folder']}/{r['out_base']}: {why}; "
                "the SHA-256 is now in conversion.json")
        if done:
            emit("second", recorded_second_decode(r))
            cv.note_kept_outputs(r)
            if state == "not compared" and text.startswith(cv.SOURCE_NOT_READ):
                not_read.setdefault(text, []).append(f"{r['out_folder']}/{r['out_base']}")
        elif refuse_suspect:
            refused.append((r, why))
        else:
            rows.append(r)
            if why.startswith((RESUME_CHANGED, RESUME_SOURCE_CHANGED, RESUME_OTHER_SERIES, RESUME_PIXEL_SIZE)):
                not_accepted(r, why)
            elif why.startswith((RESUME_NO_HASH, RESUME_PROJECTION, RESUME_COLOUR_CHANNELS, RESUME_CUT_AT_ZERO, RESUME_IN_DOUBT, RESUME_OTHER_NAMES, RESUME_VSI_CHANNELS,
                                  RESUME_LATE_DATE, RESUME_NEW_PART, RESUME_NO_TIMES, RESUME_SETTING, cv.RESUME_DAMAGED)):
                unproven.append((r, why))
                if not why.startswith(RESUME_NO_HASH):        # its pictures show another projection, whatever the OME-TIFF is
                    before[id(r)] = ""
    emit("skip", len(records) - len(rows) - len(refused) - photos)
    for why, names in not_read.items():
        log(not_compared_line(why, names))
    if refused:
        changed = [id(r) for r, why in refused if why.startswith((RESUME_CHANGED, RESUME_PIXEL_SIZE))]
        wrong_size = [id(r) for r, why in refused if why.startswith(RESUME_PIXEL_SIZE)]      # their pictures show it, too
        refuse_source(path, [r for r, _ in refused], found, versions, lambda r: id(r) in changed, emit, log, suspect=True,
                      move_pictures=lambda r: id(r) in wrong_size and move_pictures(r))
    if not rows:
        pictures_moved()
        return
    late = changed_since_catalog(path, rows[0].get("source_stamp"))
    if late:                                      # names, channels and dates would be those of the earlier file
        emit("fail", len(rows))
        log(f"ERROR {path}: {late}. {len(rows)} series not converted")
        for r in rows:
            keep_error(r, late, versions, log)
        for r, why in unproven:
            log(f"NOT ACCEPTED AS DONE {r['out_folder']}/{r['out_base']}: {why}; it is not converted again before catalog has run, the "
                "present file stays as it is")
            wrong_size_stays(r)
        pictures_moved()
        return

    xml_chars = [None]                            # characters of the OME-XML of the file (None: not known)

    def heap_text(step):
        mx = bf.jvm_max_heap()
        n = xml_chars[0]
        return (f"the Java heap ran out during {step or 'a step that is not known'} "
                f"(jvm_heap: {cfg.get('jvm_heap', '1g')}; largest heap of the JVM: "
                f"{f'{mx / 2 ** 20:.0f} MiB' if mx else 'not known'}; OME-XML of the file: "
                f"{f'{n:,} characters' if n else 'length not known'})")

    opened = []                                   # the source that is open now (one, or none)

    def open_source():
        src = Source(path)
        try:
            src = src.__enter__()
        except BaseException:
            try:
                src.close()
            except Exception:
                pass
            raise
        opened.append(src)
        return src

    def close_source():
        while opened:
            try:
                opened.pop().__exit__(None, None, None)
            except Exception:
                bf.stop_if_jvm_gone()             # Ctrl+C: nothing is left to close
                raise

    try:
        watched = Unchanged(path, file_sha256)
        src = open_source()
        used = src.used_files()
        sh = {}
        for f in used:
            watched.about_to_hash(f)
            sh[f] = digest(f)
            watched.hashed(f, sh[f])
        watched.opened()
    except _Stop:
        close_source()
        raise
    except Exception as e:
        bf.stop_if_jvm_gone()                     # Ctrl+C: the file is not at fault, nothing is recorded
        close_source()
        emit("fail", len(rows))
        log(f"ERROR opening {path}: {e!r}"[:500])
        for r in rows:
            keep_error(r, f"the source file could not be opened: {e!r}", versions, log)
        for r, why in unproven:
            log(f"NOT ACCEPTED AS DONE {r['out_folder']}/{r['out_base']}: {why}; it could not be converted again, the "
                "present file stays as it is")
            wrong_size_stays(r)
        pictures_moved()
        return
    # Nothing shows that an output of an earlier version without a SHA-256 is wrong, or one of which only the projection was
    # changed. It is moved aside only now that its source file could be opened, so that a folder whose source files are not
    # there (another disk, an archive) keeps it.
    kept = 0
    for r, why in unproven:
        if why.startswith(RESUME_NEW_PART) and set(sh.values()) == {sha for _, sha in recorded_sources(r).values()}:
            before[id(r)] = recorded_output_sha256(r)     # Bio-Formats does not read the new file with this one: "Exp.czi" beside "Exp (1) 63x.czi"
            if not force:
                rows[:] = [x for x in rows if x is not r]
                kept += 1
                emit("second", recorded_second_decode(r))
                cv.note_kept_outputs(r)
        else:
            not_accepted(r, why)
    emit("skip", kept)
    if not rows:
        close_source()
        pictures_moved()
        return
    try:
        # Before the first series: the OME-XML text of the file is made (it is kept for the series) and its length
        # is compared with the heap. A file whose length cannot be had is converted without this check.
        try:
            xml_chars[0] = int(cv.source_ome_xml_length(src)) or None
        except _Stop:
            raise
        except Exception:
            bf.stop_if_jvm_gone()
            xml_chars[0] = None
        warning = heap_warning(path, xml_chars[0], bf.jvm_max_heap(), cfg.get("jvm_heap", "1g"))
        if warning:
            log(warning)
        for n, r in enumerate(rows):
            retried = False
            while True:
                heap_step = None
                cv.set_step("")
                try:
                    info = src.series_info(int(r["series"]))
                    cut = cut_photo(path, info)               # what Bio-Formats gives now, not when `catalog` ran
                    if cut:
                        refuse_photo(r, cut, found, versions, emit, log)
                        move_pictures(r)
                        break
                    other = other_image(info, r)
                    if other:
                        emit("fail", 1)
                        log(f"FAIL {r['out_folder']}/{r['out_base']}: {other}")
                        keep_error(r, other, versions, log)
                        break
                    watched.check()                           # another image of the file met the change: nothing is read for this one
                    rep = convert_series(src, r, cfg, sh, versions, source_check=found, unchanged=watched.check)
                    ok = rep["status"] == "ok"
                    if ok:
                        emit("ok")
                        if retried:
                            emit("retried")
                        emit("second", second_decode_status(rep))
                    else:
                        emit("fail", 1)
                    log(f"{'OK  ' if ok else 'FAIL'} {r['out_folder']}/{r['out_base']}  "
                        f"{rep['uncompressed_bytes'] / 1e6:.0f}->{rep['output_bytes'] / 1e6:.0f} MB  "
                        f"{rep['seconds']['total']:.0f}s" + (HEAP_RETRY_PASSED if ok and retried else "")
                        + (f"  {rep['reason']}" if not ok and rep.get("reason") else ""))
                    second = (rep.get("verification") or {}).get("second_decoder") or {}
                    if ok and second.get("exception"):
                        # the second decoder began to read this image and could not: worth a look, no failure
                        log(f"WARNING {r['out_folder']}/{r['out_base']}: not compared by the second decoder: "
                            f"{second.get('reason')}")
                    elif ok and cv.second_decode_not_possible(r, second):
                        log(f"note: {r['out_folder']}/{r['out_base']}: not compared by the second decoder: {second.get('reason')}")
                    if second.get("warning"):                      # also of a series that failed: it can tell why
                        log(f"WARNING {r['out_folder']}/{r['out_base']}: {second['warning']}")
                    if ok and rep.get("output_sha256") != before[id(r)]:
                        move_pictures(r)
                    note = cv.lif_channel_note(rep) if ok else ""
                    if note:
                        log(f"note {r['out_folder']}/{r['out_base']}: {note}")
                except _Stop:
                    raise
                except SourceChanged as e:                    # also an earlier output that was good stays, with its record
                    emit("fail", 1)
                    log(f"FAIL {r['out_folder']}/{r['out_base']}: {e}")
                    keep_error(r, str(e), versions, log, cv.current_step())
                except Exception as e:
                    bf.stop_if_jvm_gone()
                    if not bf.out_of_java_heap(e):
                        emit("fail", 1)
                        log(f"ERROR {r['out_base']}: {e!r}"[:500])
                        keep_error(r, repr(e), versions, log, cv.current_step())
                    elif retried:
                        emit("fail", 1)
                        step = cv.current_step()
                        reason = (f"{heap_text(step)}, also when the series was converted once more. "
                                  f"{heap_advice(xml_chars[0], bf.jvm_max_heap())}")
                        try:
                            kept = cv.write_heap_failure_record(
                                r, reason, repr(e)[:500], step, cfg.get("jvm_heap", "1g"), bf.jvm_max_heap(),
                                versions, xml_chars[0]) == "kept"
                            note = HEAP_RECORD_KEPT if kept else ""
                        except Exception as e2:   # the line in run.log is written whatever happens to the record
                            note = f" conversion.json could not be written: {e2!r}"[:300]
                        log(f"ERROR {r['out_base']}: {e!r}"[:500] + f": {reason}{note}")
                    else:
                        heap_step = cv.current_step()
                if heap_step is None:
                    break
                # One more conversion of this series, with nothing of the first one left in the heap: the error
                # and what it held are gone here, the source is closed (its reader and the OME-XML text kept
                # with it), and it is opened again after a garbage collection.
                retried = True
                log(f"RETRY {r['out_folder']}/{r['out_base']}: {heap_text(heap_step)}; the source is closed and "
                    "opened again and the series is converted once more")
                src = None
                close_source()
                bf.collect_garbage()
                try:
                    src = open_source()
                except _Stop:
                    raise
                except Exception as e:
                    bf.stop_if_jvm_gone()
                    emit("fail", len(rows) - n)
                    log(f"ERROR opening {path} again: {e!r}"[:500] + f" ({len(rows) - n} series not converted)")
                    for r2 in rows[n:]:
                        keep_error(r2, f"the source file could not be opened again: {e!r}", versions, log)
                    return
    finally:
        close_source()
        pictures_moved()


def not_decoded_twice(rows: list) -> dict:
    """{why: ["<out_folder>/<out_base>", ...]} for the converted series of a format with a second decoder (verify.SECOND_DECODERS) of which it compared
    no plane (since 1.4.1; up to 1.4.0 only their number was said, KNOWN_ISSUES 184): their pixels rest on Bio-Formats alone. Not
    those for which the configuration switched it off. From the conversion records, so also those of earlier runs."""
    from .convert import recorded_conversion
    from .verify import SECOND_DECODERS
    out = {}
    for r in rows:
        status, rec = recorded_conversion(r)
        second = ((rec.get("verification") or {}).get("second_decoder") or {}) if status == "ok" else {}
        ext = str(r.get("ext") or os.path.splitext(str(r["path"]))[1]).lower()
        if status != "ok" or ext not in SECOND_DECODERS or second.get("status", "not compared") != "not compared":
            continue
        if "a picture of the label or an overview" in str(second.get("reason")):       # no recorded plane; `convert` says so in a `note:`
            continue
        if second.get("planes_unreadable"):                                            # it says that something is wrong: damaged_planes
            continue
        why = str(second.get("reason") or "") if second.get("decoder") else "an earlier release converted them without a second decoder"
        if "(for example M, the tiles of a tile scan)" in why:              # the words of 1.2.0 to 1.4.0 (verify.lif_not_compared_and_in_doubt)
            why = ('1.4.0 or an earlier version did not compare tile scans and wavelength scans of a .lif; this version does, after --steps '
                   'catalog,convert --match "[.]lif$" --force')
        if "second_decoder.enabled: false" not in str(second.get("reason")):
            out.setdefault((f"{second['decoder']}: {why}" if second.get("decoder") else why)[:300], []).append(f"{r['out_folder']}/{r['out_base']}")
    return out


def damaged_planes(rows: list) -> list:
    """["<out_folder>/<out_base> (<planes> of <planes of the series>)", ...]: the converted series of which the second decoder could not decode a plane, because
    its data are damaged in the source file, and that were converted all the same (convert.on_incomplete_source: convert; the others fail, convert.refuse_damaged_planes). From the conversion records."""
    from .convert import recorded_conversion
    out = []
    for r in rows:
        status, rec = recorded_conversion(r)
        second = ((rec.get("verification") or {}).get("second_decoder") or {}) if status == "ok" else {}
        if second.get("planes_unreadable"):
            out.append(f"{r['out_folder']}/{r['out_base']} ({second['planes_unreadable']:,} of {len(rec.get('plane_sha256') or []):,} planes)")
    return out


def file_blockers(files: list) -> list:
    """For each source file (path, records) the indices of the EARLIER files that must be finished before it
    starts, so that it finds on disk what a run with one job would find.

    Only a cellSens projection reads the output of another source file: it takes channel names from the converted
    series of its parent (lmproc/csmip.py, catalogue column raw_parent). Two files of which one names the other as
    parent are therefore converted one after the other, in the order of the catalogue."""
    paths = [os.path.normcase(os.path.abspath(str(p))) for p, _ in files]
    parents = []
    for _, records in files:
        ps = set()
        for r in records:
            rp = r.get("raw_parent")
            if isinstance(rp, str) and rp:
                ps.add(os.path.normcase(os.path.abspath(rp)))
            cp = r.get("_csmip_parents")
            if isinstance(cp, str) and cp.strip():
                try:
                    ps.update(os.path.normcase(os.path.abspath(str(x["path"]))) for x in json.loads(cp))
                except (ValueError, TypeError, KeyError):
                    pass
        parents.append(ps)
    return [[j for j in range(i) if paths[j] in parents[i] or paths[i] in parents[j]] for i in range(len(files))]


class _Stop(Exception):
    """The parent process is gone: the worker stops (raised by the worker's emit)."""


def _worker(conn, *args) -> None:
    """A worker process. Ctrl+C reaches every process of the run: this one ends with the exit code of a stopped run and
    records nothing about the file that it holds, or run_jobs() ends it when Java is busy. When only this process was told to
    end (SIGTERM), it ends with another exit code, and run_jobs() goes on without it."""
    try:
        _work(conn, *args)
    except KeyboardInterrupt:
        from . import bf
        if bf.jvm_gone():
            time.sleep(WAIT_FOR_JAVA)             # Java ends the process before this is over; its exit code says why
        os._exit(STOPPED[0])


def _work(conn, cfg: dict, versions: dict, force: bool, hcache: dict, init) -> None:
    """Its own Java virtual machine, then one source file after the other from the parent."""
    broken = None
    try:
        if init is not None:
            init()
        from .bf import start_jvm
        start_jvm(cfg.get("jvm_heap", "1g"))
    except Exception as e:                        # every file given to this worker is reported as failed
        broken = f"{type(e).__name__}: {e}".replace("\n", " ")
    while True:
        try:
            task = conn.recv()
        except (EOFError, OSError):
            return
        if task is None:
            return
        i, path, records = task

        def emit(*event, _i=i):
            try:
                conn.send((_i,) + event)
            except (OSError, ValueError):
                raise _Stop() from None

        try:
            if broken is not None:
                emit("fail", len(records))
                why = f"the worker process could not start: {broken}"
                emit("log", dt.datetime.now(), f"ERROR opening {path}: {why}"[:500])
                for r in records:
                    keep_error(r, why, versions, lambda text: emit("log", dt.datetime.now(), text))
            else:
                convert_file(path, records, force, cfg, versions, hcache, emit)
            emit("digests", _prov.hand_over_digests())
            emit("done")
        except _Stop:
            return


class _Worker:
    def __init__(self, ctx, number, cfg, versions, force, hcache, init):
        self.number = number
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=_worker, args=(child, cfg, versions, force, dict(hcache), init),
                                name=f"lmproc-convert-{number}", daemon=True)
        self.proc.start()
        child.close()                             # the parent keeps one end only: a dead worker closes the pipe
        self.file = None                          # index of the file it holds
        self.reported = 0                         # series of that file already counted
        self.given = None                         # when it got that file (UTC)


def run_jobs(files: list, n_jobs: int, force: bool, cfg: dict, versions: dict, hcache: dict, apply,
             init=None) -> None:
    """Convert `files` (a list of (path, records) in the order of the catalogue) in up to n_jobs worker processes.

    apply(i, event) is called in this process only, for the events of file 0, then file 1 and so on, each file's
    events in the order in which its worker made them: the events of the first unfinished file are passed on as
    they arrive, those of later files are held until every file before them is finished.

    A worker that stops without finishing its file (an error of the interpreter or of Java, or the process was
    ended) fails the series of that file that it had not yet reported, with one ERROR line; the other files are
    not touched and another worker is started while files remain. A file is never given to a worker twice in a
    run: a series that was being converted is left for the next run, which converts it again.

    Ctrl+C is not such a stop: KeyboardInterrupt is raised and nothing is recorded of what was not converted yet."""
    from . import bf
    from .convert import failed_since
    n = len(files)
    if not n:
        return
    ctx = mp.get_context("spawn")                 # a new interpreter on every platform: no inherited JVM or state
    blockers = file_blockers(files)
    pending, done, held = list(range(n)), set(), {i: [] for i in range(n)}
    head = 0                                      # the first file not yet finished
    workers, started = [], 0

    def deliver(i, event):
        if i == head:
            apply(i, event)
        else:
            held[i].append(event)

    def finish(i):
        nonlocal head
        done.add(i)
        while head < n and head in done:
            head += 1
            if head < n:
                for event in held[head]:
                    apply(head, event)
                held[head] = []

    def handle(w, msg):
        i, kind = msg[0], msg[1]
        if kind == "done":
            w.file, w.reported = None, 0
            finish(i)
        elif kind == "digests":
            _prov.take_digests(msg[2])
        else:
            if kind in ("skip", "fail"):
                w.reported += int(msg[2])
            elif kind == "ok":
                w.reported += 1
            deliver(i, tuple(msg[1:]))

    def lost(w):
        """The worker's process ended while it held a file."""
        w.proc.join(10)
        i = w.file
        workers.remove(w)
        w.conn.close()
        if i is None:
            return
        if w.proc.exitcode in STOPPED:
            raise KeyboardInterrupt
        time.sleep(0.5)                           # Ctrl+C reaches the workers and this process in any order: wait for
        bf.stop_if_jvm_gone()                     # the sign of it here before the file is called failed
        left = max(0, len(files[i][1]) - w.reported)
        deliver(i, ("fail", left))
        deliver(i, ("log", dt.datetime.now(),
                    f"ERROR worker process {w.number} stopped (exit code {w.proc.exitcode}) while it converted "
                    f"{files[i][0]}: {left} series of this file not finished and counted as failed; "
                    "run again to convert them"[:500]))
        for r in files[i][1] if left else ():     # those with a record were reported, or keep an earlier output
            if not failed_since(r, w.given):      # a series that failed before has its own error
                keep_error(r, f"the worker process stopped (exit code {w.proc.exitcode})", versions,
                           lambda text: deliver(i, ("log", dt.datetime.now(), text)))
        finish(i)

    def assign():
        nonlocal started
        while pending:
            i = next((k for k in pending if all(b in done for b in blockers[k])), None)
            if i is None:
                return
            for x in [x for x in workers if x.file is None and not x.proc.is_alive()]:
                lost(x)                           # it was ended while it waited: the file goes to another worker
            w = next((x for x in workers if x.file is None), None)
            if w is None:
                if len(workers) >= n_jobs:
                    return
                started += 1
                w = _Worker(ctx, started, cfg, versions, force, hcache, init)
                workers.append(w)
            pending.remove(i)
            w.file, w.reported, w.given = i, 0, dt.datetime.now(dt.timezone.utc)
            try:
                w.conn.send((i, files[i][0], files[i][1]))
            except (OSError, ValueError):
                lost(w)

    try:
        while len(done) < n:
            bf.stop_if_jvm_gone()
            assign()
            busy = [w for w in workers if w.file is not None]
            if not busy:
                continue
            ready = wait([w.conn for w in busy] + [w.proc.sentinel for w in busy])
            for w in busy:
                if w.conn not in ready and w.proc.sentinel not in ready:
                    continue
                alive = True
                try:
                    while alive and w.file is not None and w.conn.poll(0):
                        handle(w, w.conn.recv())
                except (EOFError, OSError):
                    alive = False
                if w.file is not None and (not alive or not w.proc.is_alive()):
                    try:                          # what it sent before it stopped is still taken
                        while w.file is not None and w.conn.poll(0):
                            handle(w, w.conn.recv())
                    except (EOFError, OSError):
                        pass
                    if w.file is not None:
                        lost(w)
                    else:
                        workers.remove(w)
                        w.conn.close()
        for w in workers:
            try:
                w.conn.send(None)
            except (OSError, ValueError):
                pass
        for w in workers:
            w.proc.join(30)
    finally:
        for w in workers:
            if w.proc.is_alive():
                w.proc.terminate()
                w.proc.join(10)
