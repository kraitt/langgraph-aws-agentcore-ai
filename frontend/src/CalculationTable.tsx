import type { Calculation } from "./api";
import { money } from "./format";

/** How a payout was worked out, line by line. */
export function CalculationTable({
  calculation,
}: Readonly<{ calculation: Calculation }>) {
  return (
    <div className="table-scroll calculation">
      <table aria-label="Calculation">
        <tbody>
          {calculation.lines.map((line, index) => (
            <tr key={`${String(index)} ${line.step}`}>
              <td>{line.step}</td>
              <td className="amount">{money(line.amount)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Payout</th>
            <td className="amount">{money(calculation.payout)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
