package calc

import "testing"

func TestAdd(t *testing.T) {
	cases := map[string][3]int{"positive": {2, 3, 5}, "negative": {2, -3, -1}, "zero": {7, 0, 7}}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			if got := Add(c[0], c[1]); got != c[2] {
				t.Fatalf("Add(%d, %d) = %d, want %d", c[0], c[1], got, c[2])
			}
		})
	}
}

func TestAddIsCommutative(t *testing.T) {
	if Add(2, 3) != Add(3, 2) {
		t.Fatal("Add is not commutative")
	}
}
