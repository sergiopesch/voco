// Speech worker stream: serializes bounded audio IPC and append-only delivery.
// dictationRecording.ts owns capture and recovery; each paste goes to whatever has focus.
import { invoke } from "@tauri-apps/api/core";
import { calculateVisualAudioLevelFromSamples } from "./audioLevel";
import { FIX_LISTEN } from "./fixListen";
import { errorMessage } from "./dictationRecovery";
import type { InsertionError } from "./tauri";

export type DesktopStreamEvent = "appended" | "revised" | "deferred";

// Only an explicit "no-mutation" typed nothing; an unshaped rejection may have.
function insertionOutcome(error: unknown): InsertionError["outcome"] {
  const outcome = (error as { outcome?: unknown } | null)?.outcome;
  return outcome === "no-mutation" || outcome === "rejected" ? outcome : "uncertain";
}

export function appendOnlySuffix(committed: string, text: string): string {
  if (!text.startsWith(committed)) {
    throw new Error("Recognition revised earlier words, so VOCO stopped transcribing.");
  }
  return text.slice(committed.length);
}

// A paste ends only between graphemes, so it never splits a letter from its
// combining marks, a ZWJ sequence or a surrogate pair.
const graphemes = new Intl.Segmenter(undefined, { granularity: "grapheme" });
// Whitespace and control characters: insertion.rs pastes ASCII controls as spaces.
const blank = /[\s\p{Cc}]/u;
const leadingBlanks = /^[\s\p{Cc}]+(?=[^\s\p{Cc}])/u;
const trailingBlanks = /[\s\p{Cc}]+$/u;

/** The longest start of a desktop suffix that ends between two graphemes
 * without whitespace, so every space travels inside a paste: Chromium's address
 * bar strips the spaces around pasted text, and its rich-text fields turn a
 * space pasted alone into a no-break space. Empty while there's no such end.
 * The suffix starts at one, or at the worker's text, which never starts with a
 * space. */
export function desktopChunk(suffix: string): string {
  let end = 0;
  let previous = "";
  for (const { segment, index } of graphemes.segment(suffix)) {
    if (index > 0 && !blank.test(previous) && !blank.test(segment)) end = index;
    previous = segment;
  }
  return suffix.slice(0, end);
}

/** After this much audio brings no new words, the held text goes out on its
 * own. Recognition adds words every 0.6 s or sooner 90% of the time on public
 * speech, so in 100 ms packets this releases after 0.8 s: a pause, not the
 * cadence of recognition. Counted in audio, so it can't fire while the worker
 * catches up on speech it hasn't recognized yet. */
export const QUIET_RELEASE_S = 0.75;

/** The most audio that may wait for the recognizer. A dictation further behind
 * would go on typing words said long ago. A fix types nothing meanwhile and is
 * never longer than FIX_LISTEN.longestMs, so on a busy machine it finishes late
 * instead. */
const BEHIND_S = 3;
const FIX_BEHIND_S = FIX_LISTEN.longestMs / 1000 + BEHIND_S;

/** The silence the worker feeds the recognizer for a `peek` (PEEK_S in
 * streaming.py). */
const PEEKED_S = 1.12;

/** Whether text ends a sentence: its last character is . ? ! or …, perhaps
 * followed by closing quotes or brackets. Stop leaves a space after one; a text
 * that already ends in a blank, as a space or a control is pasted, gets none. */
export function endsSentence(text: string): boolean {
  return /[.?!…][”’"')\]]*$/.test(text);
}

// Request sequence is the hypothesis identity in the worker protocol. IDs are
// scoped by the random stream session and never contain transcript content.
export interface PasteCorrelation {
  session: string;
  dictationSessionId?: number;
  deliverySeq: number;
  hypothesisSeq: number;
}

export function textLengths(text: string, prefix: string): Record<string, number> {
  // Count in one pass without allocating UTF-8 and code-point arrays for each
  // growing hypothesis. Unpaired surrogates match TextEncoder's replacement.
  let bytes = 0;
  let scalars = 0;
  for (const character of text) {
    const point = character.codePointAt(0)!;
    scalars++;
    bytes += point < 0x80 ? 1 : point < 0x800 ? 2 : point < 0x10000 ? 3 : 4;
  }
  return {
    [`${prefix}_utf16_units`]: text.length,
    [`${prefix}_utf8_bytes`]: bytes,
    [`${prefix}_unicode_scalars`]: scalars,
  };
}

const littleEndian = new Uint8Array(new Uint16Array([1]).buffer)[0] === 1;

/** A packet's samples as the worker reads `audio_f32`: little-endian float32
 * in base64. The same samples as a JSON list of numbers, in a quarter of the
 * bytes, and nothing has to print or parse 1600 numbers ten times a second. */
export function packSamples(samples: Float32Array): string {
  let bytes = new Uint8Array(samples.buffer, samples.byteOffset, samples.byteLength);
  if (!littleEndian) {
    bytes = new Uint8Array(samples.byteLength);
    const view = new DataView(bytes.buffer);
    samples.forEach((sample, index) => view.setFloat32(index * 4, sample, true));
  }
  let binary = "";
  // In pieces: a call takes only so many arguments.
  for (let start = 0; start < bytes.length; start += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(start, start + 0x8000));
  }
  return btoa(binary);
}

/** What finish() rejects with after a recognition failure: the failure's own
 * message, and what was recognized before it and still isn't typed. */
export class RecognitionFailure extends Error {
  constructor(cause: Error, readonly undelivered: string, readonly uncertain: boolean) {
    super(cause.message, { cause });
    this.name = "RecognitionFailure";
  }
}

export class DictationStream {
  private pending: Promise<void> = Promise.resolve();
  private cancelled = false;
  private failure: Error | null = null;
  private deliveryFailure: Error | null = null;
  private deliveryUncertain = false;
  private committed = "";
  // The packet being filled, and how many of its samples are captured.
  private packet: Float32Array | null = null;
  private filled = 0;
  private rate = 16000;
  private captureRate: number | null = null;
  private queuedSeconds = 0;
  private session = crypto.randomUUID();
  private seq = 0;
  private ending = false;
  private latest = "";
  private delivery: Promise<void> = Promise.resolve();
  private delivering = false;
  private latestSeq = 0;
  private committedSeq = 0;
  private deliverySeq = 0;
  private completedDeliveries = 0;
  private hypothesisCount = 0;
  private committedHypothesisCount = 0;
  private latestAt = 0;
  private pendingSince: number | null = null;
  private terminalRecorded = false;
  private capturedSamples = 0;
  private enqueuedSamples = 0;
  private respondedSamples = 0;
  private captureCallbacks = 0;
  private maxQueueAgeMs = 0;
  private activeDeliverySeq: number | null = null;
  private failedDeliverySeq: number | null = null;
  private finishResponded = false;
  private qualityInFlight = 0;
  private qualitySeq = 0;
  private qualityDropped = 0;
  private quietSamples = 0;
  private released = false;
  // After a recognition failure, finish() types what was recognized and not
  // yet typed. A revision is the one failure whose untyped words are suspect.
  private salvaging = false;
  private revised = false;
  // A fix's words, asked for once the speaker went quiet. Until they speak
  // again the quiet is held here, and Stop then has nothing left to ask.
  private peek: { text: string | null; held: Float32Array[] } | null = null;
  private signalFailure: () => void = () => {};
  private readonly failed = new Promise<void>((resolve) => { this.signalFailure = resolve; });

  private quality(event: string, fields: Record<string, number | boolean | string | null> | (() => Record<string, number | boolean | string | null>) = {}) {
    if (!this.recordDeliveryQuality) return;
    // Bound IPC independently of the native recorder's bounded disk queue.
    const qualitySeq = this.qualitySeq++;
    if (this.qualityInFlight >= 32) { this.qualityDropped++; return; }
    this.qualityInFlight++;
    // Fire and forget: recorder failures cannot block or fail dictation.
    void invoke("speech_stream", { request: {
      op: "quality", event, session: this.session,
      dictation_session_id: this.dictationSessionId, quality_seq: qualitySeq,
      quality_dropped: this.qualityDropped, ...(typeof fields === "function" ? fields() : fields),
    } }).catch(() => { this.qualityDropped++; }).finally(() => { this.qualityInFlight--; });
  }

  private terminal() {
    if (this.terminalRecorded) return;
    this.terminalRecorded = true;
    this.quality("terminal", () => ({
      outcome: this.failure || this.deliveryFailure ? "failed" : this.cancelled ? "cancelled" : this.finishResponded ? "finished" : "incomplete",
      hypothesis_count: this.hypothesisCount, delivery_count: this.deliverySeq,
      dispatched_count: this.completedDeliveries, hypothesis_seq: this.latestSeq,
      committed_hypothesis_seq: this.committedSeq,
      active_delivery_seq: this.activeDeliverySeq, failed_delivery_seq: this.failedDeliverySeq,
      pending_delivery_count: this.delivering ? 1 : 0,
      captured_samples: this.capturedSamples, enqueued_samples: this.enqueuedSamples,
      responded_samples: this.respondedSamples, buffered_samples: this.filled,
      capture_callback_count: this.captureCallbacks, sample_rate: this.captureRate,
      max_queue_age_ms: this.maxQueueAgeMs, finish_responded: this.finishResponded,
      accepted_equals_dispatched: this.latest === this.committed,
      ...textLengths(this.latest, "accepted"), ...textLengths(this.committed, "dispatched"),
    }));
  }

  constructor(
    private paste: (text: string, correlation: PasteCorrelation) => Promise<void>,
    private observed: (text: string) => void,
    private onFailure: (error: Error, kind: "recognition" | "delivery") => void,
    private onPreview: (event: DesktopStreamEvent, durationMs?: number) => void,
    private dictationSessionId?: number,
    private recordDeliveryQuality = true,
    /** A Say it check, which Rust starts as recognized, without spelling,
     * or a fix, which Rust starts leaning toward the words VOCO typed last. */
    private check: "words" | "fix" | false = false,
    /** For desktop paste, which ends each live chunk inside the words
     * (`desktopChunk`); a browser field appends exactly instead. */
    private spacesInsidePastes = false,
  ) {
    this.schedule("start");
  }

  private fail(error: unknown, reason = "transport_failed", kind: "recognition" | "delivery" = "recognition") {
    if (kind === "delivery" ? this.deliveryFailure : this.failure) return;
    const failure = error instanceof Error ? error : new Error(errorMessage(error));
    if (kind === "delivery") {
      // An uncertain destination disables all subsequent insertion, but local
      // recognition must still receive capture and the final Stop tail.
      this.deliveryFailure = failure;
    } else {
      this.failure = failure;
      this.revised = reason === "prefix_revision";
      this.dropPacket();
      this.signalFailure();
    }
    void invoke("speech_stream", {
      request: { op: "diagnostic", reason, session: this.session, dictation_session_id: this.dictationSessionId },
    }).catch(() => {});
    this.onFailure(failure, kind);
  }

  private dropPacket() {
    this.packet = null;
    this.filled = 0;
  }

  /** The samples captured since the last packet, for the worker. */
  private takePacket(): Float32Array | null {
    const packet = this.packet?.subarray(0, this.filled) ?? null;
    this.dropPacket();
    return packet?.length ? packet : null;
  }

  private schedule(op: string, audio?: Float32Array) {
    const rate = this.rate;
    const seq = this.seq++;
    const queuedAt = performance.now();
    const peek = this.peek;
    const seconds = (audio?.length ?? 0) / rate;
    this.queuedSeconds += seconds;
    const fix = this.check === "fix";
    if (this.queuedSeconds > (fix ? FIX_BEHIND_S : BEHIND_S)) {
      this.fail(new Error(`Recognition fell more than ${fix ? "fifteen" : "three"} seconds behind, so VOCO stopped transcribing.`), "backlog_limit");
      return;
    }
    const sampleStart = this.enqueuedSamples;
    this.enqueuedSamples += audio?.length ?? 0;
    const sampleEnd = this.enqueuedSamples;
    this.pending = this.pending.then(async () => {
      let phase = "transport_failed";
      try {
        if (this.cancelled || this.failure) return;
        if (op === "finish" && peek && peek.text !== null) {
          this.finishResponded = true;
          this.latestSeq = seq;
          this.latest = peek.text;
          this.observed(peek.text);
          this.deliver();
          // Only the worker's session is left, and nothing waits for its end.
          void invoke("speech_stream", { request: { op: "cancel", session: this.session, seq, dictation_session_id: this.dictationSessionId } }).catch(() => {});
          return;
        }
        const queueAgeMs = performance.now() - queuedAt;
        this.maxQueueAgeMs = Math.max(this.maxQueueAgeMs, queueAgeMs);
        const response = await invoke<{ text: string | null; mode: string; session: string; seq: number }>("speech_stream", {
          request: { op, audio_f32: audio && packSamples(audio), rate, session: this.session, seq, dictation_session_id: this.dictationSessionId, queue_age_ms: queueAgeMs, sample_start: sampleStart, sample_end: sampleEnd,
            ...(op === "start" && this.check === "words" ? { words_check: true } : {}),
            ...(op === "start" && this.check === "fix" ? { fix_check: true } : {}) },
        });
        // A stream that failed takes no late answer: finish() doesn't wait for
        // one, and its words would go out after the dictation had ended.
        if (this.cancelled || this.failure) return;
        phase = "response_invalid";
        if (response.session !== this.session || response.seq !== seq || response.mode !== "append-only") {
          throw new Error("Unexpected recognizer response");
        }
        this.respondedSamples += audio?.length ?? 0;
        if (op === "peek") {
          if (typeof response.text !== "string" || !peek) throw new Error("Invalid recognizer text");
          peek.text = response.text;
          return;
        }
        if (op === "finish") this.finishResponded = true;
        if (op === "push" && (response.text === null || response.text === this.latest)) this.quiet(audio?.length ?? 0);
        if (response.text === null) return;
        if (typeof response.text !== "string") throw new Error("Invalid recognizer text");
        const text = response.text;
        this.observed(text);
        const hypothesisRecorded = text !== this.latest || op === "finish";
        if (hypothesisRecorded) {
          this.quality("hypothesis", () => ({
            hypothesis_seq: seq, previous_hypothesis_seq: this.latestSeq,
            source: op === "finish" ? "finish" : "push",
            append_only: text.startsWith(this.latest), changed: text !== this.latest,
            queue_age_ms: queueAgeMs, sample_start: sampleStart, sample_end: sampleEnd,
            ...textLengths(text, "recognized"), ...textLengths(this.latest, "previous"),
            ...textLengths(this.committed, "committed"),
          }));
        }
        phase = "prefix_revision";
        // At its end Rust may choose another hearing of a fix than the pushes
        // showed (fix_hearing.rs).
        if (!(fix && op === "finish")) appendOnlySuffix(this.latest, text);
        if (text !== this.latest) {
          this.hypothesisCount++;
          this.latestAt = performance.now();
          if (this.pendingSince === null) this.pendingSince = this.latestAt;
          this.quietSamples = 0;
          this.released = false;
        }
        if (hypothesisRecorded) this.latestSeq = seq;
        this.latest = text;
        this.deliver();
      } catch (error) {
        if (phase === "prefix_revision") this.onPreview("revised");
        this.fail(error, phase);
      } finally {
        this.queuedSeconds -= seconds;
      }
    });
  }

  /** Whether pastes have stopped: a cancel, a failed paste, or a recognition
   * failure until finish() lets the recognized rest go. */
  private halted() {
    return this.cancelled || this.deliveryFailure !== null || (this.failure !== null && !this.salvaging);
  }

  private deliver() {
    if (this.delivering || this.halted()) return;
    // A fix's words go out whole or not at all: the last ones may replace them.
    if (this.check === "fix" && !this.finishResponded) return;
    this.delivering = true;
    this.delivery = (async () => {
      let pendingSince: number | null = null;
      try {
        while (!this.halted()) {
          const suffix = appendOnlySuffix(this.committed, this.latest);
          const chunk = this.deliverable(suffix);
          if (!chunk) break;
          const target = this.committed + chunk;
          const hypothesisSeq = this.latestSeq;
          const hypothesisCount = this.hypothesisCount;
          const deliverySeq = ++this.deliverySeq;
          const started = performance.now();
          this.activeDeliverySeq = deliverySeq;
          this.quality("delivery_requested", () => ({
            delivery_seq: deliverySeq, hypothesis_seq: hypothesisSeq,
            committed_hypothesis_seq: this.committedSeq,
            coalesced_hypotheses: Math.max(0, hypothesisCount - this.committedHypothesisCount - 1),
            pending_age_ms: started - (this.pendingSince ?? started),
            latest_age_ms: started - this.latestAt, partial: chunk.length < suffix.length,
            ...textLengths(this.committed, "committed"), ...textLengths(target, "target"),
            ...textLengths(chunk, "suffix"),
          }));
          pendingSince = this.pendingSince;
          this.pendingSince = null;
          await this.paste(chunk, {
            session: this.session, dictationSessionId: this.dictationSessionId,
            deliverySeq, hypothesisSeq,
          });
          this.completedDeliveries++;
          this.committedSeq = hypothesisSeq;
          this.committedHypothesisCount = hypothesisCount;
          this.committed = target;
          this.quality("delivery_dispatched", () => ({
            delivery_seq: deliverySeq, hypothesis_seq: hypothesisSeq,
            duration_ms: performance.now() - started,
            ...textLengths(this.committed, "committed"),
          }));
          this.activeDeliverySeq = null;
          this.onPreview("appended");
        }
      } catch (error) {
        const outcome = insertionOutcome(error);
        this.quality("delivery_failed", { delivery_seq: this.activeDeliverySeq, outcome });
        if (outcome === "no-mutation") {
          // Nothing was typed, so the whole suffix stays pending for the next
          // hypothesis or Stop. Text that may have been typed is never replayed.
          this.pendingSince = pendingSince ?? this.pendingSince;
          this.activeDeliverySeq = null;
          this.onPreview("deferred");
        } else {
          this.deliveryUncertain = outcome === "uncertain";
          this.failedDeliverySeq = this.activeDeliverySeq;
          this.activeDeliverySeq = null;
          this.fail(error, "insertion_failed", "delivery");
        }
      } finally {
        this.delivering = false;
      }
    })();
  }

  /** The part of an undelivered suffix to deliver now. Until the final text,
   * which nothing extends and so goes out whole, a desktop paste ends inside
   * the words, unless a quiet release lets the held text go, and a browser
   * field's exact append leaves a trailing space for the words it joins: the
   * extension refuses a url field that ends in one. After a release, the next
   * desktop words begin with their joining space, which goes alone, as the
   * address bar keeps a paste of only whitespace. */
  private deliverable(suffix: string) {
    const space = this.spacesInsidePastes ? leadingBlanks.exec(suffix)?.[0] : undefined;
    if (space) return space;
    if (this.finishResponded) return suffix;
    // Nothing extends a failed stream's text either, but no finish confirmed
    // it, so its trailing space stays behind, as at a quiet release.
    if (this.salvaging) return suffix.replace(trailingBlanks, "");
    if (!this.spacesInsidePastes) return suffix.trimEnd();
    return this.released ? suffix.replace(trailingBlanks, "") : desktopChunk(suffix);
  }

  /** Counts audio that brought no new words. After QUIET_RELEASE_S of it, the
   * held text, but not its trailing space, goes out through deliver(), so it
   * waits for a paste in flight; never after Stop or cancel. */
  private quiet(samples: number) {
    if (!this.spacesInsidePastes || this.ending || this.released) return;
    this.quietSamples += samples;
    if (this.quietSamples < this.rate * QUIET_RELEASE_S) return;
    this.released = true;
    this.deliver();
  }

  private ready() {
    return this.deliverable(this.latest.slice(this.committed.length)) !== "";
  }

  pushAudio(audio: Float32Array, rate: number) {
    if (this.cancelled || this.failure || this.ending) return;
    if (!Number.isInteger(rate) || rate < 8000 || rate > 96000 || !audio.every(Number.isFinite)) {
      this.fail(new Error("Invalid capture audio"), "capture_invalid");
      return;
    }
    if (!audio.length) return;
    // The first sub-frame callback already establishes sample geometry. Packet
    // sequence alone cannot detect a rate change while that frame is buffered.
    if (this.captureRate !== null && rate !== this.captureRate) {
      this.fail(new Error("Capture sample rate changed"), "capture_invalid");
      return;
    }
    this.captureCallbacks++;
    this.capturedSamples += audio.length;
    this.captureRate = rate;
    this.rate = rate;
    if (this.peek) {
      if (calculateVisualAudioLevelFromSamples(audio) < FIX_LISTEN.quietLevel) {
        this.peek.held.push(audio.slice());
        return;
      }
      // The speaker goes on: the recognizer hears the pause they made, less
      // the silence it was fed already.
      const { held } = this.peek;
      this.peek = null;
      let fed = Math.round(rate * PEEKED_S);
      for (const quiet of held) {
        const skipped = Math.min(fed, quiet.length);
        fed -= skipped;
        this.packetize(quiet.subarray(skipped));
      }
    }
    this.packetize(audio);
  }

  private packetize(audio: Float32Array) {
    const rate = this.rate;
    // Ten bounded requests per second amortize JSON/IPC work on busy desktops.
    // This adds at most 100 ms of packet collection; Stop flushes the tail below.
    // The independent three-second backlog limit and sample accounting remain.
    const count = Math.round(rate * 0.1);
    let offset = 0;
    // Fill only one packet at a time. Splicing a complete callback repeatedly
    // shifts its remaining samples and temporarily retains an unbounded buffer.
    while (offset < audio.length && !this.failure) {
      this.packet ??= new Float32Array(count);
      const end = Math.min(audio.length, offset + count - this.filled);
      this.packet.set(audio.subarray(offset, end), this.filled);
      this.filled += end - offset;
      offset = end;
      if (this.filled === count) this.schedule("push", this.takePacket()!);
    }
  }

  /** How much audio still waits for the recognizer. */
  behindMs(): number {
    return this.queuedSeconds * 1000;
  }

  /** A fix's words so far, as finish would write them, asked for while the
   * speaker is quiet. The session stays open for whatever they say next. Null
   * when they spoke again first, or the recording ended. */
  async peekWords(): Promise<string | null> {
    if (this.check !== "fix" || this.ending || this.cancelled || this.failure || this.peek) return null;
    const tail = this.takePacket();
    if (tail) this.schedule("push", tail);
    const peek = this.peek = { text: null, held: [] };
    this.schedule("peek");
    await Promise.race([this.pending, this.failed]);
    return this.peek === peek ? peek.text : null;
  }

  enqueue() {
    if (this.ending || this.cancelled || this.failure) return;
    this.ending = true;
    const tail = this.takePacket();
    if (tail) this.schedule("push", tail);
    this.schedule("finish");
  }

  cancel() {
    if (this.cancelled) return;
    this.cancelled = true;
    this.dropPacket();
    this.pending = this.pending.then(async () => {
      await invoke("speech_stream", { request: { op: "cancel", session: this.session, seq: this.seq++, dictation_session_id: this.dictationSessionId } }).catch(() => {});
      await this.delivery;
      this.terminal();
    });
  }

  /** Rejects only for recognition failures, with a RecognitionFailure.
   * `undelivered` is recognized text that was not typed; when `uncertain`,
   * its first chunk may have been. `complete` says the whole final text went
   * out, without a cancel or a failed paste, and `text` is what went out.
   * A recognition failure first lets the words recognized before it go out,
   * as the final text does: every push returned only words no later one could
   * change. Words that recognition revised are the exception, and stay
   * untyped. A failure also ends the wait for the worker, which may never
   * answer. */
  async finish(): Promise<{ undelivered: string; uncertain: boolean; complete: boolean; text: string }> {
    await Promise.race([this.pending, this.failed]);
    await this.delivery;
    if (this.failure && !this.revised && !this.cancelled) {
      this.salvaging = true;
      this.deliver();
      await this.delivery;
    }
    // Deferred ("no-mutation") text gets a few bounded retries at Stop.
    for (let attempt = 0; attempt < 3 && this.ready() && !this.halted(); attempt++) {
      await new Promise((resolve) => setTimeout(resolve, 250));
      this.deliver();
      await this.delivery;
    }
    this.terminal();
    const undelivered = this.cancelled || this.revised ? "" : this.latest.slice(this.committed.length);
    if (this.failure) throw new RecognitionFailure(this.failure, undelivered, this.deliveryUncertain);
    const complete = !this.cancelled && !this.deliveryFailure && this.finishResponded && this.latest === this.committed;
    return { undelivered, uncertain: this.deliveryUncertain, complete, text: this.committed };
  }
}
