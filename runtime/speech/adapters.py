"""Local, stateful streaming adapters. Package-owned NVIDIA runtime; no cloud service."""
from pathlib import Path
import ctypes as c
import os
import hashlib
import time
import numpy as np
from fix_search import FixSearch
ROOT=Path(__file__).resolve().parent
# MODEL-IDENTITY.json names the same digest; test_model_identity.py keeps them equal.
MODEL_SHA256='926495522ccd2626d8665283b4c9225f704ed2b45e82158984d1823f7e528b52'
class SpeechContext(c.Structure):
    # nemo_speech_asr_speech_context of the pinned NeMo-Speech.cpp revision.
    _fields_=[('size',c.c_size_t),('phrases',c.POINTER(c.c_char_p)),('phrase_count',c.c_size_t),('boost',c.c_float)]
class RecognitionOptions(c.Structure):
    # nemo_speech_asr_recognition_options; Nemotron checks the library's size.
    _fields_=[('size',c.c_size_t),('request_id',c.c_char_p),('language_code',c.c_char_p),
              ('interim_results',c.c_bool),('enable_word_time_offsets',c.c_bool),
              ('enable_automatic_punctuation',c.c_bool),('verbatim_transcripts',c.c_bool),
              ('profanity_filter',c.c_bool),('stop_history_eou_ms',c.c_int32),
              ('speech_contexts',c.POINTER(SpeechContext)),('speech_context_count',c.c_size_t),
              ('max_alternatives',c.c_int32),('enable_speaker_diarization',c.c_bool),
              ('max_speaker_count',c.c_int32)]
class Nemotron:
    def __init__(self,context=1):
        self.stream=None
        backend=os.environ.get('VOCO_NEMO_BACKEND','pool')
        if backend != 'pool':raise ValueError('unsupported backend')
        self.lib=c.CDLL(str(ROOT/'libbench_nemo_pool.so')); lib=self.lib
        def fn(name,args,result):
            f=getattr(lib,name); f.argtypes=args; f.restype=result; return f
        self.error=fn('nemo_speech_asr_last_error',[],c.c_char_p)
        create=fn('bench_create',[c.c_char_p,c.c_int],c.c_void_p)
        self.open=fn('bench_start',[c.c_void_p],c.c_void_p)
        # A start with My words passes its phrases through the C API's own options.
        self.defaults=fn('nemo_speech_asr_recognition_options_default',[],RecognitionOptions)
        self.recognize=fn('nemo_speech_asr_streaming_recognize',[c.c_void_p,c.POINTER(RecognitionOptions),c.POINTER(c.c_void_p)],c.c_int)
        if self.defaults().size != c.sizeof(RecognitionOptions): raise ValueError('speech context layout')
        self.push_f=fn('nemo_speech_asr_stream_push_f32',[c.c_void_p,c.POINTER(c.c_float),c.c_size_t,c.c_int32],c.c_int)
        self.next=fn('nemo_speech_asr_stream_next',[c.c_void_p,c.POINTER(c.c_void_p)],c.c_int)
        self.finish_f=fn('nemo_speech_asr_stream_finish',[c.c_void_p],c.c_int)
        self.text_f=fn('nemo_speech_asr_result_transcript',[c.c_void_p,c.c_size_t],c.c_char_p)
        self.final_f=fn('nemo_speech_asr_result_is_final',[c.c_void_p],c.c_bool)
        self.destroy_result=fn('nemo_speech_asr_result_destroy',[c.c_void_p],None)
        self.close_stream=fn('nemo_speech_asr_stream_close',[c.c_void_p],None)
        self.destroy_recognizer=fn('nemo_speech_asr_destroy',[c.c_void_p],None)
        model_path=Path(os.environ.get('VOCO_NEMOTRON_MODEL', str(ROOT/'models/nemotron-speech-streaming-en-0.6b.q8_0.gguf')))
        if not model_path.is_absolute(): raise ValueError('Model path must be absolute')
        with model_path.open('rb') as model_file:
            digest=hashlib.file_digest(model_file,'sha256').hexdigest()
        if digest != MODEL_SHA256:
            raise ValueError('Model integrity mismatch')
        self.sha256=digest;self.model_path=model_path
        self.fixes=None;self.searching=False
        self.recognizer=create(str(model_path).encode(),context)
        if not self.recognizer: raise RuntimeError(self.error())
    def release_stream(self):
        if self.stream:
            self.close_stream(self.stream); self.stream=None
        if self.searching:
            self.fixes.forget(); self.searching=False
    def close(self):
        self.release_stream()
        if self.fixes:
            self.fixes.close(); self.fixes=None
        if self.recognizer:
            self.destroy_recognizer(self.recognizer); self.recognizer=None
    def check(self,code):
        if code: raise RuntimeError(self.error())
    def start(self,phrases=(),boost=None,fix=None):
        self.release_stream()
        self.stream=self.open_fix(phrases,boost,fix) if fix else None
        self.searching=self.stream is not None
        if not self.stream:self.stream=self.open_boosted(phrases,boost) if phrases else self.open(self.recognizer)
        self.done='';self.last='';self.said=None
        if not self.stream:raise RuntimeError(self.error())
    def options(self,phrases,boost):
        """bench_start's options plus one speech context; the runtime copies the phrases."""
        options=self.defaults()
        options.interim_results=options.enable_automatic_punctuation=options.verbatim_transcripts=True
        if phrases:
            encoded=(c.c_char_p*len(phrases))(*[phrase.encode() for phrase in phrases])
            context=SpeechContext(c.sizeof(SpeechContext),encoded,len(phrases),boost)
            options.speech_contexts=c.pointer(context);options.speech_context_count=1
        return options
    def open_fix(self,phrases,boost,fix):
        """A stream that is also searched for what the text to fix makes likely.

        None where the search can't be loaded or fails to start: a fix is then
        heard as a dictation is.
        """
        try:
            if self.fixes is None:self.fixes=FixSearch(self.recognizer,self.model_path)
            return self.fixes.start(self.options(phrases,boost),*fix)
        except (OSError,RuntimeError,AttributeError):return None
    def heard(self):
        """What was said so far in a fix, [(text, score, beside the graph)] best first, or None."""
        return self.fixes.heard() if self.searching else None
    def open_boosted(self,phrases,boost):
        options=self.options(phrases,boost)
        stream=c.c_void_p()
        self.check(self.recognize(self.recognizer,c.byref(options),c.byref(stream)))
        return stream.value
    def drain(self):
        result=None
        while True:
            ptr=c.c_void_p();self.check(self.next(self.stream,c.byref(ptr)))
            if not ptr: break
            try:
                text=self.text_f(ptr,0).decode();result=(self.done+' '+text).strip();self.last=result
                if self.final_f(ptr):self.done=result
            finally:self.destroy_result(ptr)
        return result
    def push(self,audio,rate):
        data=np.ascontiguousarray(audio,dtype=np.float32)
        started=time.monotonic()
        self.check(self.push_f(self.stream,data.ctypes.data_as(c.POINTER(c.c_float)),len(data),rate))
        pushed=time.monotonic()
        result=self.drain()
        self.metrics={'recognizer_push_ms':(pushed-started)*1000,'result_drain_ms':(time.monotonic()-pushed)*1000}
        return result
    def finish(self):
        self.check(self.finish_f(self.stream));self.drain();self.said=self.heard();self.release_stream();return self.last
