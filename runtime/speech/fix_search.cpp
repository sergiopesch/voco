// Hears the words of a fix as what the dictation makes likely.
//
// A fix is a short phrase without context, and the recognizer's greedy decoder
// keeps only the best word at each step, so it often settles on a word that
// the whole phrase makes unlikely. This library opens an ordinary stream whose
// encoder output it also keeps, and searches that output with the model's own
// decoder over a graph of what a person may say to fix the text: fix_graph.py
// builds it. The audio is encoded once. Nothing here is loaded for a dictation.
//
// It uses the C++ classes inside libnemo_speech_asr.so, so it must be built
// from the headers of the commit that library was built from: build_fix.py.
#include <immintrin.h>
#include <nemo_speech/asr.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <memory>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

#include "ggml.h"
#include "gguf.h"
#include "model.h"
#include "recognizer.h"
#include "runner.h"

using namespace nemo_speech::asr;

// The C interface's own handles, as c_api.cpp of the pinned commit has them:
// a fix's stream is pushed, read and closed as every other.
struct nemo_speech_asr_recognizer {
    std::unique_ptr<Recognizer> impl;
};
struct nemo_speech_asr_stream {
    std::unique_ptr<RecognitionStream> impl;
    bool finished = false;
    std::optional<Result> pending_final;
};

namespace {

// Nemotron 0.6B's predictor and joint: width, output classes, the blank.
constexpr int WIDTH = 640, CLASSES = 1025, BLANK = 1024, LAYERS = 2;
// The search keeps BEAM token sequences a frame, each in at most PLACES places
// of the graph, none WORSE or more below the best, and at most SYMBOLS tokens
// a frame.
constexpr int BEAM = 32, PLACES = 64, SYMBOLS = 6, BATCH = 16;
constexpr float WORSE = 12.f;
// Threads for the prediction network while the engine's own wait; the batches
// don't depend on each other, so their number changes no result.
constexpr size_t THREADS = 3;
// How many tokens an arc that takes any stands for: the likeliest ones.
constexpr int ANY = 12;
constexpr float NEVER = -1e20f;
// One step of the encoder at the shipped look-ahead: 560 ms.
constexpr size_t STEP = 8960;

// Arc labels below 0 stand for the likeliest tokens of a kind.
enum Label { WORD_START = -1, WORD_INSIDE = -2, ANYTHING = -3, PUNCTUATION = -4 };
enum Kind : uint8_t { INSIDE, START, MARK, SPECIAL };

float add_logs(float a, float b) {
    if (a < b) std::swap(a, b);
    return b < a - 20 ? a : a + log1pf(expf(b - a));
}

__attribute__((target("avx2,fma"))) float dot(const float* a, const float* b) {
    __m256 s[4] = {_mm256_setzero_ps(), _mm256_setzero_ps(), _mm256_setzero_ps(),
                   _mm256_setzero_ps()};
    for (int i = 0; i < WIDTH; i += 32)
        for (int k = 0; k < 4; k++)
            s[k] = _mm256_fmadd_ps(
                _mm256_loadu_ps(a + i + 8 * k), _mm256_loadu_ps(b + i + 8 * k), s[k]);
    alignas(32) float t[8];
    _mm256_store_ps(t, _mm256_add_ps(_mm256_add_ps(s[0], s[1]), _mm256_add_ps(s[2], s[3])));
    return t[0] + t[1] + t[2] + t[3] + t[4] + t[5] + t[6] + t[7];
}

// out[b] += W x[b] for a batch, one row of W at a time so it stays in cache.
void multiply(
    const std::vector<float>& w, int rows, const float* const* x, float* const* out, int batch) {
    for (int r = 0; r < rows; r++)
        for (int b = 0; b < batch; b++) out[b][r] += dot(&w[(size_t)r * WIDTH], x[b]);
}

struct Weights {
    std::vector<float> embed, project, project_bias, output, output_bias;
    struct Layer {
        std::vector<float> input, hidden, input_bias, hidden_bias;
    } layer[LAYERS];
    std::vector<Kind> kinds;
    std::vector<std::string> vocab;

    Weights(const char* path, const std::vector<std::string>& words) : vocab(words) {
        ggml_context* shapes = nullptr;
        std::unique_ptr<gguf_context, void (*)(gguf_context*)> gguf(
            gguf_init_from_file(path, {/*no_alloc=*/true, &shapes}), gguf_free);
        std::unique_ptr<ggml_context, void (*)(ggml_context*)> held(shapes, ggml_free);
        std::unique_ptr<FILE, int (*)(FILE*)> file(fopen(path, "rb"), fclose);
        if (!gguf || !shapes || !file) throw std::runtime_error("model weights unreadable");
        auto read = [&](const std::string& name, size_t count) {
            const int64_t at = gguf_find_tensor(gguf.get(), name.c_str());
            const ggml_tensor* tensor = ggml_get_tensor(shapes, name.c_str());
            if (at < 0 || !tensor || (size_t)ggml_nelements(tensor) != count)
                throw std::runtime_error("model weights differ");
            std::vector<char> raw(ggml_nbytes(tensor));
            const size_t offset =
                gguf_get_data_offset(gguf.get()) + gguf_get_tensor_offset(gguf.get(), at);
            if (fseeko(file.get(), offset, SEEK_SET) ||
                fread(raw.data(), 1, raw.size(), file.get()) != raw.size())
                throw std::runtime_error("model weights unreadable");
            std::vector<float> out(count);
            if (tensor->type == GGML_TYPE_F32)
                memcpy(out.data(), raw.data(), raw.size());
            else
                ggml_get_type_traits(tensor->type)->to_float(raw.data(), out.data(), count);
            return out;
        };
        const size_t square = (size_t)WIDTH * WIDTH;
        embed = read("decoder.prediction.embed.weight", (size_t)CLASSES * WIDTH);
        for (int l = 0; l < LAYERS; l++) {
            const std::string lstm = "decoder.prediction.dec_rnn.lstm.", at = "_l" + std::to_string(l);
            layer[l].input = read(lstm + "ih" + at + ".weight", 4 * square);
            layer[l].hidden = read(lstm + "hh" + at + ".weight", 4 * square);
            layer[l].input_bias = read(lstm + "ih" + at + ".bias", 4 * WIDTH);
            layer[l].hidden_bias = read(lstm + "hh" + at + ".bias", 4 * WIDTH);
        }
        project = read("joint.pred.weight", square);
        project_bias = read("joint.pred.bias", WIDTH);
        output = read("joint.joint_net.2.weight", (size_t)CLASSES * WIDTH);
        output_bias = read("joint.joint_net.2.bias", CLASSES);
        kinds.assign(CLASSES, SPECIAL);
        for (int i = 0; i < BLANK && i < (int)vocab.size(); i++) {
            const std::string& v = vocab[i];
            const bool mark = v == "." || v == "," || v == "?" || v == "!";
            kinds[i] = v.rfind("\xe2\x96\x81", 0) == 0 ? START
                       : mark                          ? MARK
                       : v.rfind("<", 0) == 0          ? SPECIAL
                                                       : INSIDE;
        }
    }
};

// What the person may say: states, and arcs that take a token at a log cost.
struct Graph {
    std::vector<int> first, label, to;  // arcs of state s are first[s]..first[s+1]
    std::vector<float> cost, final;     // final: NEVER where nothing may end
    int start = 0, free = -1;           // free: the state of words beside the graph
};

struct Heard {
    std::string text;
    float score;
    bool free;
};

// A beam search of the transducer over the graph, one encoder frame at a time.
class Search {
   public:
    Search(const Weights& weights, Graph graph) : w_(weights), g_(std::move(graph)) {
        beam_.push_back({child(-1, BLANK), g_.start, 0.f});
    }

    void frame(const float* encoded) {
        std::vector<Hypothesis> now = beam_, done, next;
        std::unordered_map<uint64_t, int> done_at, next_at;
        float best = NEVER;
        for (int symbol = 0; symbol < SYMBOLS && !now.empty(); symbol++) {
            std::unordered_map<int, int> row;
            std::vector<int> nodes;
            for (const auto& h : now)
                if (row.emplace(h.node, (int)nodes.size()).second) nodes.push_back(h.node);
            predict(nodes);
            join(encoded, nodes);
            for (const auto& h : now) {
                const float score = h.score + logits_[(size_t)row[h.node] * CLASSES + BLANK];
                merge(done, done_at, h.node, h.place, score);
                best = std::max(best, score);
            }
            next.clear();
            next_at.clear();
            std::vector<std::vector<int>> likeliest(nodes.size());
            for (const auto& h : now) {
                const int r = row[h.node];
                const float* logit = &logits_[(size_t)r * CLASSES];
                auto extend = [&](int token, int arc) {
                    const float score = h.score + logit[token] + g_.cost[arc];
                    if (score >= best - WORSE)
                        merge(next, next_at, child(h.node, token), g_.to[arc], score);
                };
                for (int arc = g_.first[h.place]; arc < g_.first[h.place + 1]; arc++) {
                    const int label = g_.label[arc];
                    if (label >= 0) {
                        extend(label, arc);
                        continue;
                    }
                    if (likeliest[r].empty()) likeliest[r] = top(logit);
                    for (int token : likeliest[r])
                        if (label == ANYTHING || label == of(w_.kinds[token])) extend(token, arc);
                }
            }
            float top_score = best;
            for (const auto& h : next) top_score = std::max(top_score, h.score);
            prune(next, top_score);
            now.swap(next);
        }
        prune(done, best);
        beam_.swap(done);
        forget_states();
    }

    // What may have been said, best first, the same tokens at one place once.
    std::vector<Heard> heard(size_t most) const {
        std::vector<Hypothesis> ends;
        for (auto h : beam_)
            if (g_.final[h.place] > NEVER) {
                h.score += g_.final[h.place];
                ends.push_back(h);
            }
        std::sort(ends.begin(), ends.end(), better);
        std::vector<Heard> out;
        for (const auto& h : ends) {
            if (out.size() == most) break;
            std::vector<int> tokens;
            for (int n = h.node; nodes_[n].parent >= 0; n = nodes_[n].parent)
                tokens.push_back(nodes_[n].token);
            std::string text;
            for (auto t = tokens.rbegin(); t != tokens.rend(); ++t) {
                std::string piece = w_.vocab[*t];
                if (piece.rfind("\xe2\x96\x81", 0) == 0) piece.replace(0, 3, " ");
                text += piece;
            }
            out.push_back({text, h.score, h.place == g_.free});
        }
        return out;
    }

   private:
    struct State {
        float hidden[LAYERS][WIDTH], cell[LAYERS][WIDTH], out[WIDTH];
    };
    // A token sequence, as the last token and the sequence before it.
    struct Node {
        int parent, token;
        std::unique_ptr<State> state;
        std::unordered_map<int, int> children;
    };
    struct Hypothesis {
        int node, place;
        float score;
    };
    static bool better(const Hypothesis& a, const Hypothesis& b) { return a.score > b.score; }
    static int of(Kind kind) {
        return kind == START ? WORD_START : kind == INSIDE ? WORD_INSIDE : kind == MARK ? PUNCTUATION : 0;
    }

    int child(int parent, int token) {
        if (parent >= 0) {
            const auto found = nodes_[parent].children.find(token);
            if (found != nodes_[parent].children.end()) return found->second;
        }
        nodes_.push_back({parent, token, nullptr, {}});
        if (parent >= 0) nodes_[parent].children[token] = (int)nodes_.size() - 1;
        return (int)nodes_.size() - 1;
    }

    static void merge(
        std::vector<Hypothesis>& all, std::unordered_map<uint64_t, int>& at, int node, int place,
        float score) {
        const auto [found, fresh] =
            at.emplace((uint64_t)node << 32 | (uint32_t)place, (int)all.size());
        if (fresh)
            all.push_back({node, place, score});
        else
            all[found->second].score = add_logs(all[found->second].score, score);
    }

    static void prune(std::vector<Hypothesis>& all, float best) {
        std::sort(all.begin(), all.end(), better);
        std::unordered_map<int, int> places;
        size_t kept = 0;
        for (const auto& h : all) {
            if (h.score < best - WORSE) break;
            const auto found = places.find(h.node);
            if (found == places.end() && places.size() == BEAM) continue;
            if (++places[h.node] <= PLACES) all[kept++] = h;
        }
        all.resize(kept);
    }

    static std::vector<int> top(const float* logit) {
        std::vector<int> order(BLANK);
        for (int i = 0; i < BLANK; i++) order[i] = i;
        std::partial_sort(order.begin(), order.begin() + ANY, order.end(), [&](int a, int b) {
            return logit[a] > logit[b];
        });
        order.resize(ANY);
        return order;
    }

    // Keeps the prediction network's state only where the next frame starts: 13 KB
    // each, and the longest fix reaches thousands of sequences. One reached again
    // comes from the sequence before it, whose state is then known.
    void forget_states() {
        std::vector<int> kept;
        for (const auto& h : beam_) kept.push_back(h.node);
        std::sort(kept.begin(), kept.end());
        kept.erase(std::unique(kept.begin(), kept.end()), kept.end());
        for (int n : known_)
            if (!std::binary_search(kept.begin(), kept.end(), n)) nodes_[n].state.reset();
        known_.swap(kept);
    }

    // The prediction network after each of these sequences, where not yet known.
    void predict(const std::vector<int>& nodes) {
        std::vector<int> fresh;
        for (int n : nodes)
            if (!nodes_[n].state) fresh.push_back(n);
        known_.insert(known_.end(), fresh.begin(), fresh.end());
        const size_t threads = std::min(THREADS, std::max<size_t>(1, fresh.size() / 4));
        const size_t size = std::min<size_t>(BATCH, (fresh.size() + threads - 1) / threads);
        std::vector<std::thread> others;
        for (size_t t = 1; t < threads; t++)
            others.emplace_back([&, t] { predict(fresh, t * size, threads * size, size); });
        predict(fresh, 0, threads * size, size);
        for (auto& other : others) other.join();
    }

    // Every `apart`th batch of `size` of them.
    void predict(const std::vector<int>& fresh, size_t first, size_t apart, size_t size) {
        static const std::vector<float> zeros(WIDTH, 0.f);
        std::vector<float> gates(size * 4 * WIDTH);
        for (size_t from = first; from < fresh.size(); from += apart) {
            const int batch = (int)std::min(size, fresh.size() - from);
            const float *x[BATCH], *hidden[BATCH], *cell[BATCH];
            float* out[BATCH];
            State* state[BATCH];
            for (int b = 0; b < batch; b++) {
                Node& node = nodes_[fresh[from + b]];
                node.state = std::make_unique<State>();
                state[b] = node.state.get();
                x[b] = &w_.embed[(size_t)node.token * WIDTH];
                out[b] = &gates[(size_t)b * 4 * WIDTH];
            }
            for (int l = 0; l < LAYERS; l++) {
                const auto& layer = w_.layer[l];
                std::fill(gates.begin(), gates.end(), 0.f);
                for (int b = 0; b < batch; b++) {
                    const int parent = nodes_[fresh[from + b]].parent;
                    const State* before = parent >= 0 ? nodes_[parent].state.get() : nullptr;
                    hidden[b] = before ? before->hidden[l] : zeros.data();
                    cell[b] = before ? before->cell[l] : zeros.data();
                }
                multiply(layer.input, 4 * WIDTH, x, out, batch);
                multiply(layer.hidden, 4 * WIDTH, hidden, out, batch);
                for (int b = 0; b < batch; b++) {
                    float* g = out[b];
                    for (int i = 0; i < 4 * WIDTH; i++)
                        g[i] += layer.input_bias[i] + layer.hidden_bias[i];
                    const auto gate = [](float v) { return 1 / (1 + expf(-v)); };
                    for (int i = 0; i < WIDTH; i++) {
                        const float c = gate(g[WIDTH + i]) * cell[b][i] +
                                        gate(g[i]) * tanhf(g[2 * WIDTH + i]);
                        state[b]->cell[l][i] = c;
                        state[b]->hidden[l][i] = gate(g[3 * WIDTH + i]) * tanhf(c);
                    }
                    x[b] = state[b]->hidden[l];
                }
            }
            for (int b = 0; b < batch; b++) {
                out[b] = state[b]->out;
                memcpy(out[b], w_.project_bias.data(), WIDTH * sizeof(float));
            }
            multiply(w_.project, WIDTH, x, out, batch);
        }
    }

    // Log probabilities of every token after each of these sequences, here.
    void join(const float* encoded, const std::vector<int>& nodes) {
        logits_.resize(nodes.size() * CLASSES);
        std::vector<float> joined((size_t)BATCH * WIDTH);
        for (size_t from = 0; from < nodes.size(); from += BATCH) {
            const int batch = (int)std::min<size_t>(BATCH, nodes.size() - from);
            const float* x[BATCH];
            float* out[BATCH];
            for (int b = 0; b < batch; b++) {
                float* z = &joined[(size_t)b * WIDTH];
                const float* predicted = nodes_[nodes[from + b]].state->out;
                for (int i = 0; i < WIDTH; i++) z[i] = std::max(0.f, encoded[i] + predicted[i]);
                x[b] = z;
                out[b] = &logits_[(from + b) * CLASSES];
                memcpy(out[b], w_.output_bias.data(), CLASSES * sizeof(float));
            }
            multiply(w_.output, CLASSES, x, out, batch);
            for (int b = 0; b < batch; b++) {
                const float most = *std::max_element(out[b], out[b] + CLASSES);
                float sum = 0;
                for (int i = 0; i < CLASSES; i++) sum += expf(out[b][i] - most);
                const float all = most + logf(sum);
                for (int i = 0; i < CLASSES; i++) out[b][i] -= all;
            }
        }
    }

    const Weights& w_;
    const Graph g_;
    std::vector<Node> nodes_;
    std::vector<int> known_;  // the nodes with a state
    std::vector<Hypothesis> beam_;
    std::vector<float> logits_;
};

// The engine's own streaming runner, which also hands each step's encoder
// output to the search.
class Listening final : public AsrRunner {
   public:
    Listening(std::unique_ptr<AsrRunner> inner, std::shared_ptr<Search> search)
        : inner_(std::move(inner)), search_(std::move(search)) {
        stream_ = dynamic_cast<CacheStreamRunner*>(inner_.get());
        if (!stream_) throw std::runtime_error("the model doesn't stream");
    }
    void feed_audio(const float* samples, size_t count) override {
        waiting_.insert(waiting_.end(), samples, samples + count);
    }
    // The runner shows only its last step's output, so it never gets audio for
    // more than one at a time.
    StreamingUpdate step() override {
        StreamingUpdate all;
        size_t at = 0;
        do {
            const size_t count = std::min(STEP, waiting_.size() - at);
            if (count) inner_->feed_audio(&waiting_[at], count);
            at += count;
            const int before = stream_->chunks_processed();
            auto update = inner_->step();
            update.new_token_ids.insert(
                update.new_token_ids.begin(), all.new_token_ids.begin(), all.new_token_ids.end());
            all = std::move(update);
            if (stream_->chunks_processed() != before) search();
        } while (at < waiting_.size());
        waiting_.clear();
        return all;
    }
    // Two steps of silence bring out every word said, as a peek's do. The
    // engine's own ending favours a full stop so much that it can cut off the
    // last word, and a fix needs no full stop.
    StreamingUpdate finalize() override {
        waiting_.resize(waiting_.size() + 2 * STEP, 0.f);
        auto update = step();
        update.is_final = true;
        return update;
    }
    void reset() override { inner_->reset(); }
    void set_request_options(const AsrRequestOptions& options) override {
        inner_->set_request_options(options);
    }

   private:
    void search() {
        std::vector<float> encoded;
        int frames = 0, width = 0;
        stream_->take_encoder_frames(encoded, frames, width);
        if (width != WIDTH) throw std::runtime_error("the encoder's width differs");
        for (int t = 0; t < frames; t++) search_->frame(&encoded[(size_t)t * WIDTH]);
    }
    std::unique_ptr<AsrRunner> inner_;
    std::shared_ptr<Search> search_;
    CacheStreamRunner* stream_ = nullptr;
    std::vector<float> waiting_;
};

struct Fixer {
    Recognizer* recognizer;
    RnntModel* model;
    Weights weights;
    std::shared_ptr<Search> search;
    std::vector<Heard> heard;
    std::string error;
};

template <typename Work>
auto guarded(Fixer* fixer, Work work, decltype(work()) failed) {
    try {
        return work();
    } catch (const std::exception& error) {
        fixer->error = error.what();
        return failed;
    }
}

}  // namespace

extern "C" {

// Reads the decoder's weights, about 35 MB; null when the model isn't the one
// this was written for.
void* voco_fix_open(nemo_speech_asr_recognizer* recognizer, const char* model_path) {
    try {
        auto* model = dynamic_cast<RnntModel*>(recognizer->impl->model());
        if (!model || model->rnnt_config().joint_dim != WIDTH || model->vocab().size() < BLANK)
            return nullptr;
        return new Fixer{recognizer->impl.get(), model, Weights(model_path, model->vocab()), {}, {}, {}};
    } catch (const std::exception&) {
        return nullptr;
    }
}

void voco_fix_close(Fixer* fixer) { delete fixer; }

const char* voco_fix_error(Fixer* fixer) { return fixer->error.c_str(); }

// The tokens of each line of `words`: how many, then which. Returns how many
// numbers that is, and writes them when they fit in `room`.
int voco_fix_tokens(Fixer* fixer, const char* words, int* out, int room) {
    return guarded(fixer, [&] {
        std::vector<int> all;
        const std::string text = words;
        for (size_t from = 0; from <= text.size();) {
            const size_t to = std::min(text.find('\n', from), text.size());
            const auto ids = fixer->model->encode_phrase(text.substr(from, to - from));
            all.push_back((int)ids.size());
            all.insert(all.end(), ids.begin(), ids.end());
            from = to + 1;
        }
        if ((int)all.size() <= room) memcpy(out, all.data(), all.size() * sizeof(int));
        return (int)all.size();
    }, -1);
}

// Opens a stream that also searches the graph; null on failure. `states` + 1
// numbers in `first`, `states` in `final`, and an arc's label, end and cost at
// first[state]..first[state + 1].
nemo_speech_asr_stream* voco_fix_start(
    Fixer* fixer, const nemo_speech_asr_recognition_options* options, int states, const int* first,
    const int* label, const int* to, const float* cost, const float* final, int start, int free) {
    return guarded(fixer, [&]() -> nemo_speech_asr_stream* {
        const auto inside = [&](int state) { return state >= 0 && state < states; };
        if (states < 1 || !inside(start) || (free != -1 && !inside(free)) || first[0] != 0)
            throw std::runtime_error("the graph is malformed");
        for (int s = 0; s < states; s++)
            if (first[s + 1] < first[s]) throw std::runtime_error("the graph is malformed");
        const int arcs = first[states];
        for (int a = 0; a < arcs; a++)
            if (label[a] >= BLANK || label[a] < PUNCTUATION || !inside(to[a]))
                throw std::runtime_error("the graph is malformed");
        Graph graph{{first, first + states + 1}, {label, label + arcs}, {to, to + arcs},
                    {cost, cost + arcs},         {final, final + states}, start, free};
        fixer->heard.clear();
        fixer->search = std::make_shared<Search>(fixer->weights, std::move(graph));
        AsrRequestOptions asked;
        asked.verbatim_transcripts = options->verbatim_transcripts;
        asked.enable_automatic_punctuation = options->enable_automatic_punctuation;
        for (size_t i = 0; i < options->speech_context_count; i++) {
            const auto& context = options->speech_contexts[i];
            asked.speech_contexts.push_back(
                {{context.phrases, context.phrases + context.phrase_count}, context.boost});
        }
        auto runner = std::make_unique<Listening>(fixer->recognizer->make_runner(), fixer->search);
        auto stream = std::make_unique<nemo_speech_asr_stream>();
        stream->impl = std::make_unique<RecognitionStream>(
            fixer->recognizer, std::move(runner), std::move(asked), false);
        return stream.release();
    }, nullptr);
}

// Looks at what may have been said so far, best first, and says how many.
int voco_fix_heard(Fixer* fixer, int most) {
    return guarded(fixer, [&] {
        if (!fixer->search) return 0;
        fixer->heard = fixer->search->heard(std::max(0, most));
        return (int)fixer->heard.size();
    }, -1);
}

const char* voco_fix_text(Fixer* fixer, int at, float* score, bool* free) {
    const Heard& heard = fixer->heard.at(at);
    *score = heard.score;
    *free = heard.free;
    return heard.text.c_str();
}

// Forgets the last fix: its words, its sound and its graph.
void voco_fix_forget(Fixer* fixer) {
    fixer->search.reset();
    fixer->heard.clear();
}
}
