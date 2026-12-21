// Runs scan-chart on songs, and prints one line of JSON for each.
//
// Reads a JSON list from standard input. Each item has a "folder", and the
// "modifiers" from its song.ini that change how the chart is read.
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { parseChartFile, scanChartFolder } from 'scan-chart'

const phrases = list => list.map(p => [p.tick, p.length])

for (const { folder, modifiers } of JSON.parse(readFileSync(0, 'utf8'))) {
	const out = { folder }
	try {
		const names = readdirSync(folder, { withFileTypes: true }).filter(f => f.isFile()).map(f => f.name).sort()
		const files = names.map(name => ({
			fileName: name,
			// The contents of other files, such as audio, are not looked at.
			data: new Uint8Array(/\.(chart|mid|ini)$|^album\./i.test(name) ? readFileSync(join(folder, name)) : []),
		}))
		const scanned = scanChartFolder(files, { includeMd5: false })
		out.issues = (scanned.notesData?.chartIssues ?? []).map(issue => [
			issue.noteIssue,
			issue.instrument,
			issue.difficulty,
			/^\[([^\]]*)\]/.exec(issue.description)?.[1] ?? null,
		])
		out.folderIssues = scanned.folderIssues.map(issue => issue.folderIssue)
		out.metadataIssues = scanned.metadataIssues.map(issue => [issue.metadataIssue, /"(\w+)"/.exec(issue.description)?.[1]])
		const chart = files.find(file => /^notes\.mid$/i.test(file.fileName)) ?? files.find(file => /^notes\.chart$/i.test(file.fileName))
		const parsed = parseChartFile(chart.data, chart.fileName.split('.')[1].toLowerCase(), modifiers)
		out.sections = parsed.sections.map(s => [s.tick, s.name])
		out.tracks = parsed.trackData.map(track => ({
			instrument: track.instrument,
			difficulty: track.difficulty,
			starPower: phrases(track.starPowerSections),
			solos: phrases(track.soloSections),
			fills: phrases(track.drumFreestyleSections.filter(p => !p.isCoda)),
			notes: track.noteEventGroups.map(group => [group[0].tick, group.map(n => [n.type, n.length, n.flags])]),
		}))
		out.lastMs = Math.max(0, ...parsed.trackData.map(t => t.noteEventGroups.at(-1)?.[0].msTime ?? 0))
	} catch (error) {
		out.error = String(error?.message ?? error)
	}
	console.log(JSON.stringify(out))
}
