package calc

import "testing"

// Planted bug: the expected sum is wrong, so the test step must fail.
func TestAdd(t *testing.T) {
	if got := Add(2, 3); got != 6 {
		t.Fatalf("Add(2, 3) = %d, want 6", got)
	}
}
