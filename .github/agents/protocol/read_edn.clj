(ns read-edn
  (:require [cheshire.core :as json]
            [clojure.edn :as edn]
            [clojure.java.io :as io])
  (:import [clojure.lang LineNumberingPushbackReader]
           [java.io InputStreamReader StringReader]
           [java.nio.charset StandardCharsets]))

(defrecord Reference [kind id revision digest])

(def ^:private integer-token #"(?:0|-?[1-9][0-9]*)")
(def ^:private keyword-token #":[a-z][a-z0-9-]*(?:/[a-z][a-z0-9-]*)?")
(def ^:private reference-value #"(message|artifact)/([a-z][a-z0-9-]*)@([1-9][0-9]*)#([0-9a-f]{64})")
(def ^:private lexeme #"[ \t\r\n,]+|#\{|[\[\]{}]|\"(?:[^\"\\\x00-\x1f]|\\[\"\\nrtbf])*+\"|([^ \t\r\n,\[\]{}\"]+)")
(def ^:private separator #"[\t\r\n ,]")

(defn- invalid-at [source offset message]
  (let [lines (.split (.substring source 0 offset) "\r\n|\r|\n" -1)
        tail (last lines)]
    (throw (ex-info message {:line (count lines)
                             :column (inc (.codePointCount tail 0 (count tail)))}))))

(defn- int64 [token]
  (try (Long/parseLong token)
       (catch NumberFormatException _ nil)))

(defn- check-lexemes [source]
  ;; EDN can discard comments and reader forms before returning a value.
  (let [matcher (re-matcher lexeme source)
        length (count source)]
    (loop [offset 0]
      (when (< offset length)
        (.region matcher offset length)
        (when-not (.lookingAt matcher)
          (invalid-at source offset "Invalid string literal"))
        (let [end (.end matcher)
              token (.group matcher 1)]
          (when token
            (cond
              (#{"true" "false" "nil"} token) nil
              (re-matches keyword-token token) nil
              (re-matches integer-token token)
              (when-not (int64 token)
                (invalid-at source offset "Integer outside signed 64-bit range"))
              (= "#smurf/ref" token)
              (when-not (and (< end length)
                             (re-matches separator (str (.charAt source end))))
                (invalid-at source offset "Expected a separator after #smurf/ref"))
              :else (invalid-at source offset "Token outside the EDN subset")))
          (recur end))))))

(defn- read-reference [value]
  (if-let [[_ kind id revision digest] (and (string? value) (re-matches reference-value value))]
    (if-let [number (int64 revision)]
      (do
        (when (and (= kind "message") (not= number 1))
          (throw (ex-info "Message reference revision must be 1" {})))
        (->Reference kind id number digest))
      (throw (ex-info "Reference revision outside signed 64-bit range" {})))
    (throw (ex-info "Invalid #smurf/ref value" {}))))

(defn read-value
  "Read exactly one protocol EDN value from a string without checking its message schema."
  [source]
  (check-lexemes source)
  (with-open [reader (LineNumberingPushbackReader. (StringReader. source))]
    (let [eof (Object.)
          options {:eof eof :readers {'smurf/ref read-reference}}
          read-one (fn []
                     (try (edn/read options reader)
                          (catch Exception error
                            (throw (ex-info (ex-message error)
                                            {:line (.getLineNumber reader)
                                             :column (.getColumnNumber reader)}
                                            error)))))
          value (read-one)]
      (when (identical? eof value)
        (invalid-at source (count source) "Expected an EDN value"))
      (when-not (identical? eof (read-one))
        (throw (ex-info "Trailing EDN value" {:line (.getLineNumber reader)
                                             :column (.getColumnNumber reader)})))
      value)))

(defn read-file [path]
  (with-open [reader (InputStreamReader. (io/input-stream path)
                                         (.newDecoder StandardCharsets/UTF_8))]
    (read-value (slurp reader))))

(defn- json-scalar [value]
  (cond
    (keyword? value) ["keyword" (subs (str value) 1)]
    (instance? Reference value) ["ref" (:kind value) (:id value) (str (:revision value)) (:digest value)]
    (integer? value) ["int" (str value)]
    :else value))

(defn- json-text [fragment]
  (let [out (StringBuilder.)]
    (loop [pending [fragment]]
      (if-let [part (peek pending)]
        (recur (if (string? part)
                 (do (.append out part) (pop pending))
                 (into (pop pending) (rseq part))))
        (.toString out)))))

(defn- json-group [kind parts]
  (let [items (case kind
                :map (->> (partition 2 parts)
                          (map (fn [[key item]] [(json-text key) item]))
                          (sort-by first)
                          (map (fn [[key item]] ["[" key "," item "]"])))
                :set (sort (map json-text parts))
                parts)]
    [(str "[\"" (name kind) "\",[") (vec (interpose "," items)) "]]"]))

(defn dump-json [value]
  (loop [pending [[:value value]]
         fragments []]
    (if-let [[kind node] (peek pending)]
      (let [pending (pop pending)]
        (if (= kind :value)
          (let [[group children] (cond
                                   (instance? Reference node) nil
                                   (map? node) [:map (into [] cat node)]
                                   (set? node) [:set (vec node)]
                                   (vector? node) [:vector node])]
            (if group
              (recur (into (conj pending [group (count children)])
                           (map #(vector :value %)) (rseq children))
                     fragments)
              (recur pending (conj fragments (json/generate-string (json-scalar node))))))
          (let [start (- (count fragments) node)]
            (recur pending (conj (subvec fragments 0 start)
                                 (json-group kind (subvec fragments start)))))))
      (json-text (peek fragments)))))

(defn -main [args]
  (let [dump? (= "--dump-json" (first args))
        args (if dump? (rest args) args)
        args (if (= "--" (first args)) (rest args) args)
        path (first args)]
    (when-not (= 1 (count args))
      (binding [*out* *err*] (println "Usage: bb read_edn.clj [--dump-json] FILE"))
      (System/exit 2))
    (try
      (let [value (read-file path)]
        (when dump? (println (dump-json value))))
      (catch Exception error
        (let [{:keys [line column]} (ex-data error)]
          (binding [*out* *err*]
            (println (str path (when line (str ":" line ":" column))
                          ": " (ex-message error)))))
        (System/exit 1)))))

(when (= *file* (System/getProperty "babashka.file"))
  (-main *command-line-args*))
