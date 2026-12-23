(ns validate-message
  (:require [clojure.java.io :as io]
            [clojure.string :as str]
            [read-edn :as reader])
  (:import [java.time DateTimeException LocalDateTime]))

(defn- invalid [path message]
  (throw (ex-info message {:path path})))

(defn- timestamp? [value]
  (when-let [[_ y m d h minute s]
             (and (string? value)
                  (re-matches
                   #"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})\.[0-9]{3}Z"
                   value))]
    (and (not= "0000" y)
         (try
           (LocalDateTime/of (Integer/parseInt y) (Integer/parseInt m) (Integer/parseInt d)
                             (Integer/parseInt h) (Integer/parseInt minute) (Integer/parseInt s))
           true
           (catch DateTimeException _ false)))))

(defn- repo-path? [value]
  (and (string? value)
       (not (str/includes? value "\\"))
       (not (str/includes? value (str (char 0))))
       (not-any? #{"" "." ".."} (str/split value #"/" -1))))

(def ^:private leaves
  {:string string?
   :keyword keyword?
   :map #(and (map? %) (not (instance? read_edn.Reference %)))
   :nil nil?
   :id #(and (string? %) (re-matches #"[a-z][a-z0-9-]*" %))
   :positive-integer #(and (integer? %) (pos? %))
   :timestamp timestamp?
   :path repo-path?})

(declare check-value)

(defn- check-map [schemas entries value path]
  (check-value schemas :map value path)
  (let [fields (mapcat #(if (keyword? %) (get-in schemas [:fields %]) [%]) entries)
        known (set (map first fields))]
    (doseq [[key schema optional] fields]
      (if (contains? value key)
        (check-value schemas schema (get value key) (conj path key))
        (when-not optional
          (invalid (conj path key) "Missing required key"))))
    (let [extras (remove known (keys value))]
      (when-not (every? keyword? extras)
        (invalid path "Map keys must be keywords"))
      (when-let [key (first (sort-by str extras))]
        (invalid (conj path key) "Unexpected key")))))

(defn- check-collection [schemas kind schema options value path]
  (let [is-vector (= kind :vector)
        minimum (get options :min 0)]
    (when-not ((if is-vector vector? set?) value)
      (invalid path (str "Expected " kind)))
    (when (< (count value) minimum)
      (invalid path (str "Expected at least " minimum " item(s)")))
    (doseq [[index item] (map-indexed vector value)]
      (check-value schemas schema item (if is-vector (conj path index) path)))
    (when-let [key (:distinct-by options)]
      (loop [index 0 seen #{}]
        (when (< index (count value))
          (let [id (get (nth value index) key)]
            (when (contains? seen id)
              (invalid (conj path index key) "Duplicate ID"))
            (recur (inc index) (conj seen id))))))))

(defn- check-rule [schemas value path]
  (loop [pending [[:rule value path]]]
    (when-let [[schema rule current] (peek pending)]
      (let [pending (pop pending)]
        (if (not= :rule schema)
          (do (check-value schemas schema rule current)
              (recur pending))
          (do
            (when-not (and (vector? rule) (seq rule))
              (invalid current "Expected a nonempty rule vector"))
            (let [form (get (:rules schemas) (first rule))
                  operands (dec (count rule))
                  {:keys [args repeat min]} form]
              (when-not form
                (invalid (conj current 0) "Unknown rule operator"))
              (if repeat
                (when (< operands min)
                  (invalid current "Too few rule operands"))
                (when (not= operands (count args))
                  (invalid current "Wrong number of rule operands")))
              (recur (into pending
                           (map (fn [i] [(or repeat (nth args (dec i))) (nth rule i) (conj current i)]))
                           (range operands 0 -1))))))))))

(defn- matches-shape? [schemas schema value path]
  (try
    (check-value schemas schema value path)
    true
    (catch clojure.lang.ExceptionInfo error
      (if (contains? (ex-data error) :path)
        false
        (throw error)))))

(defn- check-value [schemas schema value path]
  (if (keyword? schema)
    (if (= schema :rule)
      (check-rule schemas value path)
      (when-not ((get leaves schema) value)
        (invalid path (str "Expected " schema))))
    (let [[op first-arg second-arg] schema
          args (rest schema)]
      (case op
        :map (check-map schemas args value path)
        (:vector :set) (check-collection schemas op first-arg second-arg value path)
        :maybe (when (some? value) (check-value schemas first-arg value path))
        :ref (when-not (and (instance? read_edn.Reference value)
                            (or (nil? first-arg) (= first-arg (:kind value))))
               (invalid path (str "Expected " (when first-arg (str first-arg " ")) "#smurf/ref")))
        :enum (when-not (some #(= value %) args)
                (invalid path (str "Expected one of " (str/join ", " args))))
        :or (when-not (some #(matches-shape? schemas % value path) args)
              (invalid path "Value does not match any allowed shape"))))))

(defn validate
  "Throw with an EDN path in ex-data at the first invalid path, or return nil."
  [schemas message]
  (check-value schemas (:envelope schemas) message [])
  (let [message-type (:type message)
        body-schema (get-in schemas [:bodies message-type])
        missing (Object.)]
    (when-not body-schema
      (invalid [:type] (if (namespace message-type)
                         "Unsupported extension message type"
                         "Unknown message type")))
    (check-value schemas body-schema (:body message) [:body])
    (doseq [[source expected target yes no] (get-in schemas [:checks message-type])]
      (let [actual (get-in message source missing)
            matches (if (= :present expected) (not (identical? actual missing)) (= actual expected))]
        (when-let [schema (if matches yes no)]
          (check-value schemas schema (get-in message target missing) target))))))

(defn -main [args]
  (let [args (if (= "--" (first args)) (rest args) args)
        path (first args)]
    (when-not (= 1 (count args))
      (binding [*out* *err*] (println "Usage: bb --classpath DIR validate_message.clj FILE"))
      (System/exit 2))
    (try
      (let [schema-file (io/file (.getParentFile (io/file *file*)) "message_schemas.edn")]
        (validate (reader/read-file schema-file) (reader/read-file path)))
      (catch Exception error
        (let [{location :path :keys [line column]} (ex-data error)]
          (binding [*out* *err*]
            (println (str path ":"
                          (cond location (str (pr-str location) ": ")
                                line (str line ":" column ": ")
                                :else " ")
                          (ex-message error)))))
        (System/exit 1)))))

(when (= *file* (System/getProperty "babashka.file"))
  (-main *command-line-args*))
