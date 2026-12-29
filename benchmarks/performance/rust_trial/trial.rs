//! Native kernels for the isolated MemoWagon experiment. No database or model access.
use pyo3::prelude::*;
use std::collections::HashSet;

// SequenceMatcher with junk and autojunk disabled, for the bounded phrases only.
// Longest contiguous block, breaking ties by earliest left then right start.
fn matches(a: &[char], b: &[char]) -> usize {
    if a.is_empty() || b.is_empty() {
        return 0;
    }
    let mut prev = vec![0usize; b.len() + 1];
    let mut best = (0, 0, 0);
    for (i, x) in a.iter().enumerate() {
        let mut diagonal = 0;
        for (j, y) in b.iter().enumerate() {
            let run = if x == y { diagonal + 1 } else { 0 };
            diagonal = prev[j + 1];
            prev[j + 1] = run;
            if run > best.2 {
                best = (i + 1 - run, j + 1 - run, run);
            }
        }
    }
    let (i, j, k) = best;
    if k == 0 {
        return 0;
    }
    k + matches(&a[..i], &b[..j]) + matches(&a[i + k..], &b[j + k..])
}

fn ratio(a: &[char], b: &[char]) -> f64 {
    (2 * matches(a, b)) as f64 / (a.len() + b.len()) as f64
}

#[pyfunction]
fn similarity(query: &str, example: &str) -> PyResult<f64> {
    if query == example {
        return Ok(1.0);
    }
    let (mut a, mut b) = (
        query.chars().collect::<Vec<_>>(),
        example.chars().collect::<Vec<_>>(),
    );
    if a.len() > b.len() {
        std::mem::swap(&mut a, &mut b);
    }
    let (n, m) = (a.len(), b.len());
    if n < 4 || n * 2 < m {
        return Ok(0.0);
    }
    if m > 256 {
        return Err(pyo3::exceptions::PyValueError::new_err(
            "short phrases only",
        ));
    }
    let left: HashSet<_> = a.iter().copied().collect();
    let right: HashSet<_> = b.iter().copied().collect();
    let common = left.intersection(&right).count();
    if common < 3 {
        return Ok(0.0);
    }
    let whole = ratio(&a, &b);
    if whole < 0.55 {
        return Ok(0.0);
    }
    let local = if n == m {
        whole
    } else {
        b.windows(n).map(|w| ratio(&a, w)).fold(0.0, f64::max)
    };
    let overlap = (2 * common) as f64 / (left.len() + right.len()) as f64;
    Ok((0.5 * whole + 0.3 * local + 0.2 * overlap) * (n as f64 / m as f64).powf(0.25))
}

#[pyfunction]
fn relevant(text: &str, anchors: Vec<String>) -> bool {
    anchors.iter().any(|word| text.contains(word.as_str()))
}

#[pyfunction]
fn index_keys(text: &str, units: Vec<String>) -> Vec<i64> {
    let mut terms = HashSet::new();
    let chars: Vec<_> = text.chars().collect();
    for (i, ch) in chars.iter().enumerate() {
        let len = match ch {
            'a'..='z' | '0'..='9' => 3,
            '一'..='鿿' => 2,
            _ => continue,
        };
        if let Some(chunk) = chars.get(i..i + len) {
            terms.insert(chunk.iter().collect::<String>());
        }
    }
    terms.extend(units.iter().map(|u| format!("@{u}")));
    let mut hash = blake2b_simd::Params::new();
    hash.hash_length(8);
    terms
        .iter()
        .map(|t| i64::from_be_bytes(hash.hash(t.as_bytes()).as_bytes().try_into().unwrap()))
        .collect()
}

// Non-overlapping anchors match Python re.finditer on literal Han bigrams.
fn offsets(s: &[char], key: &[char]) -> Vec<usize> {
    let mut out = Vec::new();
    let mut i = 0;
    while !key.is_empty() && i + key.len() <= s.len() {
        if s[i..i + key.len()] == *key {
            out.push(i);
            i += key.len();
        } else {
            i += 1;
        }
    }
    out
}

#[pyfunction]
fn near(words: Vec<String>, text: &str, anchors: Vec<String>) -> bool {
    let b: Vec<_> = text.chars().collect();
    for word in words {
        let a: Vec<_> = word.chars().collect();
        for pair in &anchors {
            let key: Vec<_> = pair.chars().collect();
            for i in offsets(&a[..a.len().min(240)], &key) {
                for j in offsets(&b, &key) {
                    for delta in 0..=2.min(i).min(j) {
                        if let (Some(x), Some(y)) = (
                            a.get(i - delta..i - delta + 4),
                            b.get(j - delta..j - delta + 4),
                        ) {
                            let shared: HashSet<_> = x.iter().filter(|c| y.contains(c)).collect();
                            if shared.len() >= 3 && matches(x, y) >= 3 {
                                return true;
                            }
                        }
                    }
                }
            }
        }
    }
    false
}

#[pymodule]
fn memo_trial(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(similarity, m)?)?;
    m.add_function(wrap_pyfunction!(relevant, m)?)?;
    m.add_function(wrap_pyfunction!(index_keys, m)?)?;
    m.add_function(wrap_pyfunction!(near, m)?)?;
    Ok(())
}
