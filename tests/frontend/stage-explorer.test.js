import { beforeEach, describe, expect, test } from 'vitest';
import { $, loadApp, text } from './helpers.js';

const activeTick = () => [...document.querySelectorAll('.range-ticks .active')].map(tick => tick.textContent);

function moveSlider(value) {
  $('#progressSlider').value = value;
  $('#progressSlider').dispatchEvent(new Event('input'));
}

beforeEach(loadApp);

describe('stage explorer', () => {
  test('starts on the source footage', () => {
    expect(text('#statusText')).toBe('SOURCE FOOTAGE');
    expect(text('#stageCount')).toBe('01 — 04');
    expect(activeTick()).toEqual(['VIDEO']);
    expect($('#rangeFill').style.width).toBe('0%');
    expect(document.querySelectorAll('#pointLayer .feature-point').length).toBeGreaterThan(0);
  });

  test.each([
    [19, 'SOURCE FOOTAGE', '01', 'VIDEO'],
    [20, 'FEATURE POINTS', '02', 'POINTS'],
    [47, 'FEATURE POINTS', '02', 'POINTS'],
    [48, 'SPATIAL WIREFRAME', '03', 'WIREFRAME'],
    [75, 'SPATIAL WIREFRAME', '03', 'WIREFRAME'],
    [76, '3D RECONSTRUCTION', '04', '3D MODEL']
  ])('slider at %i shows %s', (value, name, index, tick) => {
    moveSlider(value);

    expect(text('#statusText')).toBe(name);
    expect(text('#stageIndex')).toBe(index);
    expect(text('#stageCount')).toBe(index + ' — 04');
    expect(activeTick()).toEqual([tick]);
    expect($('#rangeFill').style.width).toBe(value + '%');
  });

  test.each([
    [0, 'SOURCE FOOTAGE'],
    [1, 'FEATURE POINTS'],
    [2, 'SPATIAL WIREFRAME'],
    [3, '3D RECONSTRUCTION']
  ])('tick %i jumps to %s', (tick, name) => {
    moveSlider(tick === 0 ? 100 : 0);
    $(`[data-tick="${tick}"]`).click();

    expect(text('#statusText')).toBe(name);
    expect(activeTick()).toEqual([$(`[data-tick="${tick}"]`).textContent]);
  });

  test('the model fades in as the photo fades out', () => {
    expect($('#modelLayer').style.opacity).toBe('0');
    expect($('#scene').style.getPropertyValue('--photo-opacity')).toBe('1');

    moveSlider(100);

    expect($('#modelLayer').style.opacity).toBe('1');
    expect($('#scene').style.getPropertyValue('--photo-opacity')).toBe('0');
  });

  test('reset goes back to the start', () => {
    moveSlider(100);
    $('#resetButton').click();

    expect($('#progressSlider').value).toBe('0');
    expect(text('#statusText')).toBe('SOURCE FOOTAGE');
    expect(activeTick()).toEqual(['VIDEO']);
  });
});

test('the menu button opens and closes the navigation', () => {
  const nav = $('.nav-links');
  expect(nav.classList.contains('menu-open')).toBe(false);

  $('.menu-button').click();
  expect(nav.classList.contains('menu-open')).toBe(true);

  $('.menu-button').click();
  expect(nav.classList.contains('menu-open')).toBe(false);
});
