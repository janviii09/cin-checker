const longDate = new Intl.DateTimeFormat('en-IN', { dateStyle: 'long', timeZone: 'UTC' })
const dateAndTime = new Intl.DateTimeFormat('en-IN', { dateStyle: 'long', timeStyle: 'short' })
const rupees = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  minimumFractionDigits: 0,
})

/** For a date with no time, such as "2026-10-13". It must not shift by time zone. */
export function formatDate(isoDate: string): string {
  return longDate.format(new Date(`${isoDate}T00:00:00Z`))
}

/** For an exact moment, shown in the viewer's own time zone. */
export function formatMoment(isoDateTime: string): string {
  return dateAndTime.format(new Date(isoDateTime))
}

export function formatRupees(amount: string): string {
  return rupees.format(Number(amount))
}
