import { useState, type FormEvent } from "react";
import { day } from "../format";
import { useAccuracy, useForecast } from "../queries";
import { Badge, Button, Card, ErrorText } from "./ui";

function AccuracyCard() {
  const accuracy = useAccuracy();
  if (!accuracy.data) return <ErrorText error={accuracy.error} />;
  const { forecast_error, simple_guess_error, days_tested } = accuracy.data;
  return (
    <Card>
      <h3 className="font-semibold">How accurate is it?</h3>
      <p className="mt-1 text-sm text-slate-500">
        Replayed the last {days_tested} days, each predicted only from earlier sales (simulated demo data).
      </p>
      <div className="mt-3 grid grid-cols-2 gap-3 text-center">
        <div className="rounded-lg bg-emerald-50 p-3">
          <p className="text-2xl font-semibold text-emerald-700">{(forecast_error * 100).toFixed(1)}%</p>
          <p className="text-xs text-slate-600">StockPilot error</p>
        </div>
        <div className="rounded-lg bg-slate-100 p-3">
          <p className="text-2xl font-semibold text-slate-600">{(simple_guess_error * 100).toFixed(1)}%</p>
          <p className="text-xs text-slate-600">"Same as last week" error</p>
        </div>
      </div>
    </Card>
  );
}

export function ForecastView() {
  const [temp, setTemp] = useState<number | undefined>();
  const [draft, setDraft] = useState("");
  const forecast = useForecast(temp);

  function whatIf(event: FormEvent) {
    event.preventDefault();
    setTemp(draft === "" ? undefined : Number(draft));
  }

  const data = forecast.data;
  return (
    <div className="grid gap-6 lg:grid-cols-3">
      <div className="space-y-4 lg:col-span-2">
        <Card>
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h3 className="font-semibold">{data ? `Forecast for ${day(data.day)}` : "Forecast"}</h3>
              {data && (
                <p className="text-sm text-slate-500">
                  {data.max_temp_c}°C ({data.weather_source})
                </p>
              )}
            </div>
            <form onSubmit={whatIf} className="flex items-end gap-2 text-sm">
              <label>
                <span className="block text-xs text-slate-500">What if it is... (°C)</span>
                <input
                  type="number"
                  min={-20}
                  max={50}
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  placeholder="real forecast"
                  className="w-32 rounded-lg border border-slate-300 px-2 py-1.5"
                />
              </label>
              <Button type="submit" variant="secondary">
                Update
              </Button>
            </form>
          </div>
          <ErrorText error={forecast.error} />

          {data && (
            <table className="mt-4 w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="pb-2">Dish</th>
                  <th className="pb-2 text-right">Expected</th>
                  <th className="pb-2 pl-4">Why</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.dishes.map((dish) => (
                  <tr key={dish.name}>
                    <td className="py-2">{dish.name}</td>
                    <td className="py-2 text-right tabular-nums">{dish.expected_sales}</td>
                    <td className="py-2 pl-4 text-slate-500">{dish.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </Card>

        {data && (
          <Card>
            <h3 className="font-semibold">Ingredients needed</h3>
            <table className="mt-3 w-full text-sm">
              <thead className="text-left text-xs uppercase tracking-wide text-slate-500">
                <tr>
                  <th className="pb-2">Ingredient</th>
                  <th className="pb-2 text-right">Needed</th>
                  <th className="pb-2 text-right">In stock</th>
                  <th className="pb-2 text-right">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {data.ingredients.map((item) => (
                  <tr key={item.name}>
                    <td className="py-2">{item.name}</td>
                    <td className="py-2 text-right tabular-nums">
                      {item.needed} {item.unit}
                    </td>
                    <td className="py-2 text-right tabular-nums">
                      {item.in_stock} {item.unit}
                    </td>
                    <td className="py-2 text-right">
                      {item.enough ? <Badge tone="green">Enough</Badge> : <Badge tone="amber">Order more</Badge>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        )}
      </div>
      <AccuracyCard />
    </div>
  );
}
