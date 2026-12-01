import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { Avatar, initials } from './Avatar.jsx'

afterEach(cleanup)

const URL = 'https://cdn.example/a.png'

test('132 AC16: an avatar URL shows an <img> with no alt, no referrer, lazy, inside "Assigned to <name>"', () => {
  render(<Avatar name="Ana Lee" url={URL} />)
  const wrapper = screen.getByRole('img', { name: 'Assigned to Ana Lee' })
  expect(wrapper.getAttribute('title')).toBe('Ana Lee')
  const img = wrapper.querySelector('img')
  expect([img.getAttribute('src'), img.getAttribute('alt'), img.getAttribute('referrerpolicy'), img.getAttribute('loading')])
    .toEqual([URL, '', 'no-referrer', 'lazy'])
})

test('132 AC17: no URL shows the initials, with the same accessible name', () => {
  render(<Avatar name="Ana Lee" url={null} />)
  const wrapper = screen.getByRole('img', { name: 'Assigned to Ana Lee' })
  expect(wrapper.querySelector('img')).toBeNull()
  expect(wrapper.textContent).toBe('AL')
})

test('132 AC18: an image load error falls back to the initials', () => {
  render(<Avatar name="Ana Lee" url={URL} />)
  const wrapper = screen.getByRole('img', { name: 'Assigned to Ana Lee' })
  fireEvent.error(wrapper.querySelector('img'))
  expect(wrapper.querySelector('img')).toBeNull()
  expect(wrapper.textContent).toBe('AL')
})

test('132 AC19: no name renders nothing', () => {
  const { container } = render(<Avatar name={null} url={URL} />)
  expect(container.innerHTML).toBe('')
})

test('132 Q3: initials are the first letters of the first two words', () => {
  expect([initials('Ana Lee'), initials('ana'), initials('  bo  van ng ')]).toEqual(['AL', 'A', 'BV'])
})
