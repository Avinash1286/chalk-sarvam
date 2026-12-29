export function Pip({
  talk = false,
  shock = false,
}: {
  talk?: boolean;
  shock?: boolean;
}) {
  return (
    <svg
      className={"pip " + (talk ? "talk" : "")}
      viewBox="0 0 124 119"
      aria-hidden="true"
    >
      <ellipse cx="62" cy="110" rx="39" ry="5" fill="#ece7f9" />
      <g
        stroke="#302544"
        strokeWidth="3.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path
          d="M46 88l-6 15q-12 0-8 6h13l6-16M77 89l6 15q12 0 8 6H78l-6-16"
          fill="#392951"
        />
        <path d="M26 69Q9 70 9 50M99 67q14 1 15-20" fill="none" />
        <path
          fill="#ffbf32"
          d="M46 25Q60 -12 75 24Q113 11 99 48Q131 67 98 79Q107 112 68 94Q37 118 35 87Q-2 89 21 57Q-1 28 35 32Z"
        />
        <path d="M29 67Q34 97 66 85Q89 96 96 76" fill="#ff952d" stroke="none" />
        <g className="eyes" fill="#fff">
          <ellipse cx="49" cy="49" rx="13" ry="17" />
          <ellipse cx="75" cy="48" rx="13" ry="17" />
        </g>
        <g fill="#302544">
          <ellipse cx="52" cy="51" rx="4" ry="7" />
          <ellipse cx="77" cy="50" rx="4" ry="7" />
        </g>
        <path
          fill="#f87474"
          className="mouth"
          d={
            shock
              ? "M53 72a9 10 0 1 0 18 0a9 10 0 1 0 -18 0"
              : "M51 68q11 20 23-2q-12 5-23 2Z"
          }
        />
        <path d="M29 62l6-1M89 60l6-1" stroke="#ec7353" strokeWidth="6" />
      </g>
    </svg>
  );
}
