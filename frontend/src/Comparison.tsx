import { Component, useRef, useState } from 'react'
import { ArrowRight, BedDouble, Check, ChevronLeft, ChevronRight, ImageOff, Plane, Star, X } from 'lucide-react'
import './comparison.css'

type Leg = {
  origin: string, destination: string, departure?: string, arrival?: string,
  airline: string, number?: string, minutes?: number
}
type Flight = {
  query: { departure: string, return_date?: string }, price: number,
  legs: Leg[], minutes?: number, layovers: { airport: string, minutes: number }[]
}
type Hotel = {
  name: string, images: string[], originals?: string[], rating?: number, reviews?: number, price: number,
  nightly?: number, estimated: boolean, nights: number,
  query: { check_in: string, check_out: string, destination: string }
}
export type ComparisonData = {
  currency: string, adults: number, limit: number | null, cheapest: number | null,
  budget?: { amount: number, basis: string }, scope: 'both' | 'flight' | 'accommodation',
  flights: Flight[], hotels: Hotel[], statuses: Record<string, string>,
  pairs: {flight: number, hotel: number, total: number}[]
}

function duration(minutes?: number) {
  if (!minutes) return 'Time unavailable'
  return [minutes >= 60 && Math.floor(minutes / 60) + 'h', minutes % 60 && minutes % 60 + 'm'].filter(Boolean).join(' ')
}
function day(date?: string) {
  return date ? new Date(date.slice(0, 10) + 'T00:00:00').toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : ''
}
function clock(time?: string) { return time?.slice(11, 16) || '—' }

function Photos({ hotel }: { hotel: Hotel }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [index, setIndex] = useState(0)
  const [failed, setFailed] = useState<string[]>([])
  const urls = hotel.images.filter(url => !failed.includes(url))
  const current = urls[index % urls.length]
  const arrows = urls.length > 1 && <>
    <button className="before" aria-label="Previous photo" onClick={() => setIndex(index + urls.length - 1)}><ChevronLeft /></button>
    <button className="after" aria-label="Next photo" onClick={() => setIndex(index + 1)}><ChevronRight /></button>
    <small>{index % urls.length + 1} / {urls.length}</small>
  </>
  return <div className="photos">
    {current ? <>
      <button className="enlarge" aria-label={'View photos of ' + hotel.name} onClick={() => { setOpen(true); dialog.current?.showModal() }}>
        <img src={current} alt={hotel.name} loading="lazy" referrerPolicy="no-referrer"
          onError={() => setFailed(old => [...old, current])} />
      </button>
      {arrows}
      <dialog ref={dialog} onClose={() => setOpen(false)} aria-label={hotel.name} onKeyDown={event => {
        if (event.key === 'ArrowRight') setIndex(index + 1)
        if (event.key === 'ArrowLeft') setIndex(index + urls.length - 1)
      }}>
        <button className="close-photo" aria-label="Close gallery" onClick={() => dialog.current?.close()}><X /></button>
        {open && <img src={hotel.originals?.[hotel.images.indexOf(current)] ?? current}
          alt={hotel.name} referrerPolicy="no-referrer"
          onError={e => { if (e.currentTarget.src !== current) e.currentTarget.src = current }} />}
        {arrows}
        <b>{hotel.name}</b>
      </dialog>
    </> : <span><ImageOff />Photo unavailable</span>}
  </div>
}

function Empty({ status }: { status?: string }) {
  const message = status === 'empty' ? 'No results for these dates.'
    : status === 'timeout' ? 'The search timed out. Availability is unknown.'
    : status === 'unavailable' ? 'Search failed. Availability is unknown.'
    : status === 'ok' ? 'No priced options matched the dates, party, currency and budget.'
    : 'No search results yet.'
  return <div className="empty-offers">{message}</div>
}

export default class Comparison extends Component<{data: ComparisonData}> {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  render() {
    return this.state.failed
      ? <p role="alert">Cards couldn’t load. Reload this trip to try again.</p>
      : <Options data={this.props.data} />
  }
}

function Options({ data: d }: {data: ComparisonData}) {
  const [flight, setFlight] = useState(d.pairs[0]?.flight ?? 0)
  const [hotel, setHotel] = useState(d.pairs[0]?.hotel ?? 0)
  const [fastest, setFastest] = useState(false)
  const [rated, setRated] = useState(false)
  const [allFlights, showFlights] = useState(false)
  const [allHotels, showHotels] = useState(false)
  const fmt = new Intl.NumberFormat('en', { style: 'currency', currency: d.currency,
    currencyDisplay: d.currency === 'JPY' ? 'symbol' : 'code', minimumFractionDigits: 0, maximumFractionDigits: 2 })
  const money = (price: number) => fmt.format(price)
  const each = d.budget?.basis === 'per_person'
  const divisor = each ? d.adults : 1
  const price = (amount: number) => money(amount / divisor)
  const budget = d.budget?.amount ?? d.limit
  const unit = each ? 'per person' : 'total'
  const pair = d.pairs.find(p => p.flight === flight && p.hotel === hotel)
  const total = d.scope === 'both' ? pair?.total
    : d.scope === 'flight' ? d.flights[flight]?.price : d.hotels[hotel]?.price
  const over = d.limit && d.cheapest && d.cheapest > d.limit
  const flights = d.flights.map((item, i) => ({item, i}))
  const hotels = d.hotels.map((item, i) => ({item, i}))
    .filter(({i}) => !d.pairs.length || d.pairs.some(p => p.flight === flight && p.hotel === i))
  if (fastest) flights.sort((a, b) => (a.item.minutes ?? Infinity) - (b.item.minutes ?? Infinity))
  if (rated) hotels.sort((a, b) => (b.item.rating ?? 0) - (a.item.rating ?? 0))
  const chooseFlight = (i: number) => {
    setFlight(i)
    const matches = d.pairs.filter(p => p.flight === i)
    if (matches.length && !matches.some(p => p.hotel === hotel)) setHotel(matches[0].hotel)
  }
  const flightSection = useRef<HTMLElement>(null)
  const staySection = useRef<HTMLElement>(null)
  const bar = useRef<HTMLDivElement>(null)
  function jump(section: HTMLElement | null) {
    if (!section || !bar.current) return
    section.style.scrollMarginTop = bar.current.offsetHeight + 'px'
    section.scrollIntoView({ block: 'start' })
    section.focus({ preventScroll: true })
  }
  const combined = d.scope === 'both'
  return <div className="comparison">
    <div className="result-header" ref={bar}>
    <div className="budget-strip" aria-live="polite">
      <div>
        <small>{combined ? 'Flight + accommodation' : d.scope === 'flight' ? 'Flight' : 'Accommodation'} · {each ? 'average per person' : 'total'}</small>
        <strong>{total ? price(total) : over ? 'Over budget' : 'No verified total'}</strong>
        {total && each && d.adults > 1 && <span>{money(total)} for {d.adults} adults</span>}
        {pair && !each && <span>{money(d.flights[flight].price)} + {money(d.hotels[hotel].price)}</span>}
      </div>
      <div>
        <small>{budget ? 'Budget ' + money(budget) + ' ' + unit : 'No budget set'}</small>
        {total && budget && <b>{money(Math.max(0, budget - total / divisor))} left{each && ' per person'}</b>}
        {over && <b>Lowest {price(d.cheapest!)} {unit}</b>}
      </div>
    </div>
    {combined && <div className="jump-options">
      <button onClick={() => jump(flightSection.current)}><Plane />Flights ({flights.length})</button>
      <button onClick={() => jump(staySection.current)}><BedDouble />Stays ({hotels.length})</button>
    </div>}
    </div>
    {each && d.adults > 1 && <p className="hint">Per-person estimates split the quoted costs equally among {d.adults} adults.</p>}
    {combined && <p className="hint">{pair
      ? 'Select a flight to see matching stays. If needed, we select the lowest-priced compatible stay.'
      : 'These options are shown separately. No complete combination was verified within the dates and budget.'}</p>}
    <div className={'offer-grid' + (combined ? '' : ' single')}>
      {d.scope !== 'accommodation' && <section ref={flightSection} tabIndex={-1}>
        <div className="offer-title"><Plane /><h3>Flight</h3>
          <select aria-label="Sort flights" value={+fastest} onChange={e => { setFastest(e.target.value === '1'); showFlights(true) }}>
            <option value="0">Lowest price</option><option value="1">Shortest flight</option>
          </select>
        </div>
        {!flights.length && <Empty status={d.statuses.search_flights} />}
        {flights.filter(({i}, n) => allFlights || n < 3 || i === flight).map(({ item: f, i }) => {
          const start = f.legs[0], end = f.legs[f.legs.length - 1]
          const stops = f.legs.length - 1
          const selected = flight === i && !!total
          return <div key={i} className={'option' + (selected ? ' chosen' : '')}>
            <button className="fare" aria-pressed={selected} disabled={combined && !pair} onClick={() => chooseFlight(i)}>
              <span className="fare-head"><span className="radio">{selected && <Check />}</span>
                <b>{[...new Set(f.legs.map(l => l.airline))].join(' · ')}</b>
                <small>{day(f.query.departure)}{f.query.return_date && ' – ' + day(f.query.return_date)} {f.query.departure.slice(0,4)}</small>
              </span>
              <span className="route">
                <span><strong>{clock(start.departure)}</strong>{start.origin}</span>
                <span className="journey">{duration(f.minutes)}<i><Plane /></i>
                  {stops ? stops + (stops === 1 ? ' stop' : ' stops') + ' · ' + f.legs.slice(1).map(l => l.origin).join(', ') : 'Nonstop'}
                </span>
                <span><strong>{clock(end.arrival)}</strong>{end.destination} {day(end.arrival)}</span>
              </span>
              <span className="fare-foot"><small>{f.query.return_date ? 'Round trip' : 'One way'} · {each ? 'per person' : 'all adults'}</small><strong>{price(f.price)}</strong></span>
            </button>
            <details><summary>Outbound details</summary>
              {f.legs.map((leg, j) => <div className="leg" key={j}>
                <b>{leg.origin} <ArrowRight /> {leg.destination}</b> · {leg.number || leg.airline} · {duration(leg.minutes)}
                <p>{day(leg.departure)} {clock(leg.departure)} – {day(leg.arrival)} {clock(leg.arrival)}</p>
                {j < stops && <em>{duration(f.layovers[j]?.minutes)} transfer at {leg.destination}</em>}
              </div>)}
              {f.query.return_date && <small>Return schedule unavailable in this search.</small>}
            </details>
          </div>
        })}
        {flights.length > 3 && <button className="more" onClick={() => showFlights(!allFlights)}>{allFlights ? 'Show fewer' : 'See all ' + flights.length + ' flights'}</button>}
      </section>}
      {d.scope !== 'flight' && <section ref={staySection} tabIndex={-1}>
        <div className="offer-title"><BedDouble /><h3>Accommodation</h3>
          <select aria-label="Sort accommodation" value={+rated} onChange={e => { setRated(e.target.value === '1'); showHotels(true) }}>
            <option value="0">Lowest price</option><option value="1">Top rated</option>
          </select>
        </div>
        {!hotels.length && <Empty status={d.statuses.search_hotels} />}
        {hotels.filter(({i}, n) => allHotels || n < 3 || i === hotel).map(({item: h, i}) => {
          const selected = hotel === i && !!total
          return <div className={'option stay' + (selected ? ' chosen' : '')} key={i}>
            <Photos hotel={h} />
            <button className="stay-info" aria-pressed={selected} disabled={combined && !pair} onClick={() => setHotel(i)}>
              <span className="fare-head"><b>{h.name}</b><span className="radio">{selected && <Check />}</span></span>
              {h.rating && <span className="rating"><Star /> {h.rating} {h.reviews && <small>({h.reviews.toLocaleString()} reviews)</small>}</span>}
              <small>{h.query.destination} · {day(h.query.check_in)} – {day(h.query.check_out)}</small>
              <strong>{h.estimated && '≈ '}{price(h.price)}{each && <small> / person</small>}</strong>
              <small>{h.nights} night{h.nights !== 1 && 's'} · {money(h.nightly ?? h.price / h.nights)}/room per night</small>
            </button>
          </div>
        })}
        {hotels.length > 3 && <button className="more" onClick={() => showHotels(!allHotels)}>{allHotels ? 'Show fewer' : 'See all ' + hotels.length + ' stays'}</button>}
      </section>}
    </div>
    <p className="hint">Times are local. Prices are search snapshots and may change. ≈ indicates a stay estimated from the nightly rate.</p>
  </div>
}
