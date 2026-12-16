package auth

import "strings"

// ExactChange checks the full before/after snapshot, even when the chosen scope
// is present. Different identities are never interchangeable.
func ExactChange(old, after Inventory, kind, scope string) bool {
	if old.Check(kind, scope) != "missing" || after.Check(kind, scope) != "granted" || len(after) != len(old)+1 {
		return false
	}
	seen := map[Scope]int{}
	for _, x := range old {
		seen[x]++
	}
	for _, x := range after {
		if x.Type == kind && x.Name == scope {
			continue
		}
		if seen[x] == 0 {
			return false
		}
		seen[x]--
	}
	return true
}

// Do not offer new grants if a broader scope may already cover the operation.
// Recheck the specific endpoint and resource with the same identity instead.
func (inv Inventory) MayOverlap(kind, scope string) bool {
	for _, x := range inv {
		if x.Type != kind {
			continue
		}
		switch {
		case strings.HasPrefix(scope, "wiki:") && (x.Name == "wiki:wiki" || x.Name == "wiki:wiki:readonly"):
			return true
		case strings.HasPrefix(scope, "docx:") && (x.Name == "docx:document" || strings.HasPrefix(x.Name, "drive:drive")):
			return true
		case strings.HasPrefix(scope, "base:") && strings.HasPrefix(x.Name, "bitable:app"):
			return true
		}
	}
	return false
}
