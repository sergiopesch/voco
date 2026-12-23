"""New sentences, written before the rule was in VOCO and never used to tune it.

{typed|wanted} marks what was typed wrong. Synthetic text."""
G=dict(hmid="""
The {bill|pill} should be taken with a glass of water.
Tell them the {quarry|query} was answered last week.
I will {ride|write} to the council about the broken lamp.
She hung the {towel|bell} above the garden gate.
The {profit|prophet} in the story lived in the desert.
Please {close|clothe} the children before you go outside.
We found a {bat|bag} hanging in the old barn.
The {crowd|cloud} over the hills looked very dark.
Our {guide|guard} waited beside the main entrance.
My brother plays the {base|bass} in a small band.
There was a {pear|pair} of shoes under the bed.
The {lock|log} was too heavy for one person to lift.
He ordered the {salmon|salad} and a glass of juice.
Bring a {pen|pan} because we need to cook the eggs.
The {fair|fare} to the airport was more than I expected.
We should {delay|display} the posters near the stairs.
Give the {parrot|carrot} to the rabbit in the corner.
The {ceiling|sealing} on the jar was broken when it came.
I was {walking|working} on the budget until ten last night.
A small {goat|coat} was hanging on the back of the chair.
They {past|passed} the library on the way to school.
Leave the {tray|train} at the second station after the bridge.
The {main|mane} of the horse was brushed every morning.
You need a {stronger|longer} rope to reach the bottom.
Her {ankle|uncle} drives a taxi in the city centre.
""".strip().splitlines(),hfirst="""
{Steel|Still} no answer from the plumber about the leak.
{Fighting|Lighting} in the hall needs to be replaced soon.
{Ferries|Berries} are cheaper at the market this week.
{Hats|Cats} sleep for most of the day in winter.
""".strip().splitlines(),hlast="""
We can talk about the plan over {launch|lunch}.
He left his umbrella on the {boss|bus}.
The museum has a new room full of {maps|masks}.
Could you pass me the {solved|salt}?
""".strip().splitlines(),htwo="""
The {cook|book} on the {label|table} belongs to my sister.
Pick up the {mail|nail} and the {hummer|hammer} from the shed.
Her {sun|son} will {sale|sail} across the bay in June.
""".strip().splitlines(),hinsert="""
The door {|to} the cellar is always locked at night.
We have {|never} been to that restaurant with the children.
""".strip().splitlines(),hdelete="""
The window in the {the|} kitchen is still open.
You can {always|} borrow my bike on Saturday.
""".strip().splitlines(),hnumber="""
The bus takes {thirty|thirteen} minutes from the station to here.
Set the oven to {seventy|seventeen} degrees below the usual heat.
Chapter {four|nine} explains how the engine was built.
""".strip().splitlines(),hname="""
Give the keys to {Harriet|Harry} when you see them tomorrow.
The team from {Brighton|Brixton} won the match last night.
We are staying with {Joan|John} until the house is ready.
Send the contract to {Stewart|Susan} for a signature.
""".strip().splitlines())
