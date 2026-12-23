(ns read-edn-test
  (:require [cheshire.core :as json]
            [clojure.java.io :as io]
            [clojure.test :refer [deftest is run-tests testing]]
            [read-edn :as reader]))

(def ^:private examples ".github/agents/protocol/examples")
(def ^:private digest (apply str (repeat 64 "a")))
(def ^:private reference (str "#smurf/ref \"artifact/sample@1#" digest "\""))

(deftest reads-typed-values
  (is (= [Long/MIN_VALUE Long/MAX_VALUE :some/key "some/key" true false nil
          "Unicode: \u03bb\n\r\t\b\f\"\\"]
         (reader/read-value
          "[-9223372036854775808,9223372036854775807 :some/key \"some/key\" true false nil \"Unicode: \u03bb\\n\\r\\t\\b\\f\\\"\\\\\"]")))
  (is (= (reader/->Reference "artifact" "sample" 1 digest)
         (reader/read-value reference)
         (reader/read-value (str "#smurf/ref,\t\"artifact/sample@1#" digest "\""))))
  (is (= (reader/->Reference "artifact" "sample" 2 digest)
         (reader/read-value (str "#smurf/ref \"artifact/sample@2#" digest "\""))))
  (is (= 8 (count (reader/read-value
                   (str "#{0 false :a \"a\" [] {} " reference
                        " {:kind \"artifact\" :id \"sample\" :revision 1 :digest \"" digest "\"}}")))))
  (let [value (apply str (repeat 16000 "\n"))]
    (is (= value (reader/read-value (str "\"" (apply str (repeat 16000 "\\n")) "\""))))))

(deftest rejects-non-subset-edn
  (doseq [source (json/parse-string (slurp (io/file examples "invalid" "reader-cases.json")))]
    (is (thrown? clojure.lang.ExceptionInfo (reader/read-value source)) (pr-str source))))

(deftest reads-protocol-fixtures
  (doseq [file ["assignment.edn" "report.edn" "review.edn" "findings.edn" "triage.edn"]]
    (is (map? (reader/read-file (io/file examples "valid" file))) file))
  (doseq [file ["assignment-comment.edn" "findings-duplicate-member.edn"]]
    (is (thrown? clojure.lang.ExceptionInfo
                 (reader/read-file (io/file examples "invalid" file)))
        file))
  (testing "Reader does not check the message schema"
    (is (map? (reader/read-file (io/file examples "invalid" "report-missing-summary.edn"))))))

(let [{:keys [fail error]} (run-tests)]
  (when (pos? (+ fail error))
    (System/exit 1)))
